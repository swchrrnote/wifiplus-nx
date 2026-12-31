# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Nintendo's wlan module in an Arm emulator, with or without our module, plus simple stand-ins for its surroundings."""
import struct, sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parents[2] / "tools")]
import places, wlan_patch
from unicorn import (Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_MEM_INVALID,
                     UC_HOOK_MEM_WRITE, UC_PROT_ALL, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE)
from unicorn.arm64_const import *

BASE, MAIN_SIZE = 0x7100000000, 0x52F000
HEAP, HEAP_SIZE, EDGE = 0x5000000000, 0x800000, 0x5100000000
STACK, STACK_SIZE, STOP = 0x6000000000, 0x10000, 0x6100000000
CHIP_RAM, CHIP_RAM_BASE = 0x4000000000, 0x180000
X = [UC_ARM64_REG_X0 + i for i in range(29)] + [UC_ARM64_REG_X29, UC_ARM64_REG_X30]
D8 = [UC_ARM64_REG_D0 + i for i in range(8, 16)]
RET = bytes.fromhex("c0035fd6")
# The chip's answer to reading "switch_sec_cfg" (struct switch_a3_sec_status)
def sec_status(keyed=1, magic=0x43455353, version=1):
    return struct.pack("<IHH8B4I", magic, version, 32, 1, 1, 8, 0, 0, 0, keyed, 0, 0, 0, 0, 0)


RX, RO, RW = UC_PROT_READ | UC_PROT_EXEC, UC_PROT_READ, UC_PROT_READ | UC_PROT_WRITE


def up(n):
    return n + 0xFFF & ~0xFFF


def signed(v):
    return struct.unpack("<i", struct.pack("<I", v & 0xFFFFFFFF))[0]


class Wlan:
    """main and subsdk0 are NSO files as bytes. Without subsdk0 this is the original module, or one with an IPS file.
    Addresses in main are given as those of 20.3.0, and at() turns them into those of the version at hand."""

    def __init__(self, main, subsdk0=None):
        self.v = places.VERSIONS[main[0x40:0x54].hex()]
        self.uc = uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
        self.regions, self.errors, self.stubs = [], [], {}
        for at, nso in ((0, main), (MAIN_SIZE, subsdk0)):
            if nso:
                self.load(BASE + at, nso)
        uc.mem_map(HEAP, HEAP_SIZE, RW)
        uc.mem_map(EDGE, 0x2000, RW)  # data placed at its end is followed by nothing
        uc.mem_map(STACK, STACK_SIZE, RW)
        uc.mem_map(STOP, 0x1000, RX)
        self.next, self.iovars, self.log, self.fail, self.deepest = HEAP, [], [], {}, 0
        self.settings = {"wpa_auth": 0, "wsec": 0}
        self.sec_status = sec_status()
        uc.hook_add(UC_HOOK_MEM_INVALID, self.bad_access)
        uc.hook_add(UC_HOOK_INTR, self.system_call)
        self.start_up()
        self.stub_all()

    def load(self, base, nso):
        _, segments, zeroed = wlan_patch.read_nso(nso)
        end = segments[2][0] + len(segments[2][1]) + zeroed
        self.uc.mem_map(base, up(end), UC_PROT_ALL)
        for i, (at, data) in enumerate(segments):
            size = up(len(data) if i < 2 else end - at)
            self.uc.mem_write(base + at, data)
            self.uc.mem_protect(base + at, size, (RX, RO, RW)[i])
            self.regions.append((base + at, size, (3, 3, 4)[i], (5, 1, 3)[i]))

    def at(self, address):
        if self.v.places is None or not 0 <= address < MAIN_SIZE:  # our module and stand-ins
            return address
        return self.v.places[address]

    # ---- memory and calls
    def alloc(self, n, fill=b"\0"):
        at, self.next = self.next, self.next + (n + 31 & ~15)
        assert self.next < HEAP + HEAP_SIZE, "test heap is full"
        self.uc.mem_write(at, fill * n)
        return at

    def put(self, data):
        at = self.alloc(len(data))
        self.w(at, data)
        return at

    def at_edge(self, data):
        """Places data right before unmapped memory, so that reading too far is caught."""
        self.w(EDGE + 0x2000 - len(data), data)
        return EDGE + 0x2000 - len(data)

    def r(self, at, n):
        return bytes(self.uc.mem_read(at, n))

    def w(self, at, data):
        if data:
            self.uc.mem_write(at, bytes(data))

    def r32(self, at):
        return struct.unpack("<I", self.r(at, 4))[0]

    def r64(self, at):
        return struct.unpack("<Q", self.r(at, 8))[0]

    def w32(self, at, v):
        self.w(at, struct.pack("<I", v & 0xFFFFFFFF))

    def w64(self, at, v):
        self.w(at, struct.pack("<Q", v))

    def text(self, at):
        out = b""
        while not out.endswith(b"\0"):
            out += self.r(at + len(out), 1)
        return out[:-1].decode()

    def bad_access(self, uc, kind, address, size, value, _):
        raise AssertionError(f"bad memory access at {address:#x} from {uc.reg_read(UC_ARM64_REG_PC) - BASE:#x}")

    def call(self, address, *args, limit=20_000_000):
        """Calls an address in main (as an offset) and checks the rules every function must follow."""
        uc, sp = self.uc, STACK + STACK_SIZE - 0x40
        uc.mem_write(STACK, b"\xA5" * (STACK_SIZE - 0x40))
        for i in range(31):
            uc.reg_write(X[i], args[i] & (1 << 64) - 1 if i < len(args) else 0xDEAD000000000000 + i)
        for i, reg in enumerate(D8):
            uc.reg_write(reg, 0xD00D000000000000 + i)
        uc.reg_write(UC_ARM64_REG_SP, sp)
        uc.reg_write(UC_ARM64_REG_X30, STOP)
        uc.emu_start(BASE + self.at(address), STOP, count=limit)
        assert uc.reg_read(UC_ARM64_REG_PC) == STOP, f"{address:#x} did not return"
        assert uc.reg_read(UC_ARM64_REG_SP) == sp, f"{address:#x}: stack pointer not restored"
        assert [uc.reg_read(X[i]) for i in range(19, 30)] == [0xDEAD000000000000 + i for i in range(19, 30)], \
            f"{address:#x}: registers changed"
        assert [uc.reg_read(r) for r in D8] == [0xD00D000000000000 + i for i in range(8)]
        used = self.r(STACK, STACK_SIZE - 0x40).lstrip(b"\xA5")
        self.deepest = max(self.deepest, len(used))
        self.stack = used
        return uc.reg_read(UC_ARM64_REG_X0)

    def run(self, begin, end, **regs):
        """Runs part of a function. Registers are given as x0=..., and all others must be kept if callee-saved."""
        uc, sp = self.uc, STACK + STACK_SIZE - 0x800
        for i in range(31):
            uc.reg_write(X[i], regs.get(f"x{i}", 0xDEAD000000000000 + i))
        uc.reg_write(UC_ARM64_REG_SP, sp)
        begin, end = self.at(begin), self.at(end)
        uc.emu_start(BASE + begin, BASE + end, count=100_000_000)
        assert uc.reg_read(UC_ARM64_REG_PC) == BASE + end and uc.reg_read(UC_ARM64_REG_SP) == sp
        return uc.reg_read(UC_ARM64_REG_X0)

    # ---- the system
    def system_call(self, uc, number, _):
        svc = struct.unpack("<I", self.r(uc.reg_read(UC_ARM64_REG_PC) - 4, 4))[0] >> 5 & 0xFFFF
        if svc == 6:  # QueryMemory: tells which kind of memory an address belongs to
            out, address = uc.reg_read(UC_ARM64_REG_X0), uc.reg_read(UC_ARM64_REG_X2)
            begin, end = 0, 1 << 64
            for at, size, kind, permission in self.regions:
                if at <= address < at + size:
                    self.w(out, struct.pack("<QQIIIIII", at, size, kind, 0, permission, 0, 0, 0))
                    break
                begin, end = (max(begin, at + size), end) if at + size <= address else (begin, min(end, at))
            else:
                self.w(out, struct.pack("<QQIIIIII", begin, end - begin, 0x10 if end == 1 << 64 else 0, 0, 0, 0, 0, 0))
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif svc == 0x26:  # Break
            self.errors.append("start-up code reported an error")
        elif svc == 0x27:  # OutputDebugString
            self.errors.append(self.r(uc.reg_read(UC_ARM64_REG_X0), uc.reg_read(UC_ARM64_REG_X1)).decode())
        else:
            raise AssertionError(f"unexpected system call {svc:#x}")

    def start_up(self):
        """Runs wlan's own start-up code: it relocates main, then finds and links every other module in memory."""
        dynamic, modules = BASE + self.at(0x16F968), BASE + self.at(0x21A8F0)
        # As the entry point at 0x34..0x54 does. An endless loop there means that a module was not accepted.
        for function in (0x4B0, 0x6A0):
            self.call(function, BASE, dynamic)
        assert not self.errors, self.errors
        self.modules, node = [], self.r64(modules + 8)
        while node != modules:
            self.modules.append(self.r64(node + 40) - BASE)
            node = self.r64(node + 8)

    def stub(self, address, fn):
        """Replaces a function of wlan. A second call for the same address replaces the first."""
        address = self.at(address)
        if address is None:
            return
        known, self.stubs[address] = address in self.stubs, fn
        if known:
            return

        def run(uc, at, size, _):
            fn = self.stubs[address]
            result = fn(*[uc.reg_read(X[i]) for i in range(fn.__code__.co_argcount)])
            uc.reg_write(UC_ARM64_REG_X0, (result or 0) & (1 << 64) - 1)
        self.uc.mem_write(BASE + address, RET)
        self.uc.hook_add(UC_HOOK_CODE, run, begin=BASE + address, end=BASE + address)

    def answer(self, name, note):
        """Records a request to the chip and returns its result."""
        self.iovars.append(note)
        code = self.fail.get(name, 0)
        return code(note) if callable(code) else code

    def stub_all(self):
        def set_buffer(wl, name, ifidx, buf, n):
            name, data = self.text(name), self.r(buf, n & 0xFFFFFFFF) if buf else b""
            assert wl == self.wl
            result = self.answer(name, ("set", name, ifidx & 0xFFFFFFFF, data))
            if result == 0:
                self.settings[name] = data
            return result

        def get_buffer(wl, name, ifidx, buf, n):
            name = self.text(name)
            result = self.answer("get " + name, ("get", name, ifidx & 0xFFFFFFFF, n))
            if result == 0:
                value = self.settings.get(name, b"")
                if name == "switch_sec_cfg":  # reading it gives the status, not what was set
                    assert wl == self.wl
                    value = self.sec_status
                self.w(buf, value[:n].ljust(n, b"\0"))
            return result

        def set_int(wl, name, value, ifidx):
            name = self.text(name)
            assert wl == self.wl
            result = self.answer(name, ("int", name, ifidx & 0xFFFFFFFF, value & 0xFFFFFFFF))
            if result == 0:
                self.settings[name] = value & 0xFFFFFFFF
            return result

        def get_int(wl, name, out, ifidx):
            self.w32(out, self.settings.get(self.text(name), 0))

        def ioctl(wl, command, buf, n, write, ifidx):
            data = self.r(buf, n) if write & 1 and buf else b""
            if not write & 1:
                self.w(buf, bytes(n))
            return self.answer(command, ("ioctl", command & 0xFFFFFFFF, ifidx & 0xFFFFFFFF, data))

        def note(name):
            def fn(a, b):
                self.log.append((name, a, b & 0xFFFFFFFF))
            return fn

        def set_state(wpa_s, state):
            self.log.append(("state", wpa_s, state & 0xFFFFFFFF))
            self.w32(wpa_s + 0x318, state)

        def supplicant_event(uc, at, size, _):
            wpa_s, event, data = (uc.reg_read(X[i]) for i in range(3))
            self.log.append(("event", wpa_s, event & 0xFFFFFFFF, self.r(data, 0x138)[8:12] if data else b""))
            if event & 0xFFFFFFFF != 0x38:  # that one runs for real, for the others only the state changes
                if wpa_s and event & 0xFFFFFFFF in (0, 1, 0xB):
                    self.w32(wpa_s + 0x318, 0 if event & 0xFFFFFFFF else 6)
                uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

        def deauthenticate(wpa_s, reason):
            self.log.append(("deauthenticate", wpa_s, reason & 0xFFFFFFFF))
            self.w32(wpa_s + 0x318, 0)

        def report(wpa_s, level, news, details, n):
            self.log.append(("report", wpa_s, level & 0xFFFFFFFF, news & 0xFFFFFFFF, details, n))

        for address in (0x2440, 0x24C0, 0x2560):
            self.stub(address, lambda n: self.alloc(n))
        self.stub(0x2720, lambda data, n: self.put(self.r(data, n)))
        for address in (0x2460, 0x2630, 0x265D0, 0x26E20, 0x6DC20, 0x6CB10, 0x66B10, 0x61BC0):
            self.stub(address, lambda: 0)
        self.stub(0x6FE10, set_buffer)
        self.stub(0x6FA70, get_buffer)
        self.stub(0x22C0, lambda out: self.w(out, bytes(16)))  # the time
        self.stub(0x1E660, deauthenticate)
        self.stub(0x26C80, lambda s: self.log.append(("start timer", s)))
        self.stub(0x28050, lambda sm, sender, frame, n: self.log.append(("key message", self.r(frame, n))))
        self.stub(0xDF568, lambda settings: 0)
        self.report = STOP + 0x800
        self.stub(self.report - BASE, report)
        self.stub(0x6FFF0, set_int)
        self.stub(0x6FB90, get_int)
        self.stub(0x6F570, ioctl)
        self.stub(0x1D990, note("cancel timer"))
        self.stub(0x1E010, set_state)
        self.stub(0x2FB60, note("port enabled"))
        self.stub(0x2FB80, note("port valid"))
        self.uc.hook_add(UC_HOOK_CODE, supplicant_event, begin=BASE + self.at(0x3FA20),
                         end=BASE + self.at(0x3FA20))

    # ---- wlan's objects, as far as the tested code reads them
    def objects(self, ifidx=0):
        """Creates the driver, one interface and its supplicant."""
        self.wl = self.alloc(0x11100)
        table = self.alloc(0x1188 * 4)
        self.w64(self.wl + 0x10ED8, table)
        self.w(table + 0x11A4, b"wlan0\0")
        self.w32(self.wl + 0x11020, 0xFFFFFFFF)
        self.drv, self.wpa_s, self.interfaces = self.alloc(0x400), self.alloc(0xC00), self.alloc(0x100)
        self.shared = self.interfaces
        self.other_wpa_s = self.alloc(0xC00)
        other = self.alloc(0x400)
        for drv, wpa_s, index in ((other, self.other_wpa_s, 5), (self.drv, self.wpa_s, ifidx)):
            self.w64(drv, self.shared)
            self.w(drv + 0x2C, b"wlan0\0")
            self.w32(drv + 0x44, index)
            self.w64(drv + 0x48, wpa_s)
            self.w32(drv + 0x120, 2)
            self.w64(drv + 0x170, self.wl)
            self.w64(wpa_s + 0x298, self.alloc(0x800))
            self.w64(wpa_s + 0x2A8, self.alloc(0x200))
            self.w64(wpa_s + 0x2B0, self.report)
            self.w64(wpa_s + 0x288, BASE + self.at(0x16B8D8))
            self.w64(wpa_s + 0x490, 0x200008A40)
            self.w64(wpa_s + 0x118, self.alloc(0x500))
        self.w64(self.interfaces, other + 8)
        self.w64(other + 8, self.drv + 8)
        self.w64(self.drv + 8, self.interfaces)
        self.ifidx = ifidx

    def bss(self, elements, ssid, beacon=b""):
        at = self.alloc(0xB8 + len(elements) + len(beacon))
        self.w(at + 0x30, bytes.fromhex("06aabbccddee"))
        self.w(at + 0x3C, ssid)
        self.w64(at + 0x60, len(ssid))
        self.w32(at + 0x68, 5180)
        self.w(at + 0x6E, b"\x11\0")
        self.w64(at + 0xA8, len(elements))
        self.w64(at + 0xB0, len(beacon))
        self.w(at + 0xB8, elements + beacon)
        return at

    def network(self, ssid, passphrase):
        at = self.alloc(0x700)
        self.call(0x459C0, at)  # wlan's defaults
        self.w64(at + 0x18, self.put(ssid))
        self.w64(at + 0x20, len(ssid))
        self.w32(at + 0x88, 1)
        self.w64(at + 0x90, self.put(passphrase + b"\0") if passphrase is not None else 0)
        self.w32(at + 0xF4, 2)
        self.w32(at + 0xE8, 0x10)
        self.w32(at + 0xFC, 2)
        return at

    def associate(self, bss, network, own_ie, wep_key=None):
        """Calls the driver's associate operation as the supplicant does. Returns (result, requests to the chip)."""
        ssid_len = self.r64(bss + 0x60)
        work, connection, p = self.alloc(0x40), self.alloc(0x18), self.alloc(0x190)
        self.w64(connection + 8, bss)
        self.w64(connection + 16, network)
        self.w64(work + 0x20, self.wpa_s)
        self.w64(work + 0x30, connection)
        self.w64(self.wpa_s + 0x750, work)
        self.w32(self.wpa_s + 0x318, 5)
        for at in (0, 8):
            self.w64(p + at, bss + 0x30)
        self.w64(p + 0x10, bss + 0x3C)
        self.w64(p + 0x18, ssid_len)
        self.w32(p + 0x24, 5180)
        self.w64(p + 0x60, self.put(own_ie))
        self.w64(p + 0x68, len(own_ie))
        for at, v in ((0x54, 0xFFFFFFFF), (0x70, 2), (0x74, 0x10), (0x78, 0x10), (0x80, 2), (0x84, 1)):
            self.w32(p + at, v)
        if wep_key:  # static WEP: no element of our own, the key itself and the cipher WEP40
            self.w64(p + 0x68, 0)
            self.w64(p + 0x90, self.put(wep_key))
            self.w64(p + 0xB0, len(wep_key))
            for at, v in ((0x70, 0), (0x74, 2), (0x78, 2), (0x80, 4)):
                self.w32(p + at, v)
        self.iovars.clear()
        assert self.r64(BASE + self.at(0x16B8D8) + 80) == BASE + self.at(0x62850)
        result = signed(self.call(0x62850, self.drv, p))
        return result, list(self.iovars)

    def event(self, kind, status=0, reason=0, data=b"", ifidx=None, flags=0, address=bytes.fromhex("06aabbccddee")):
        """Delivers a chip event through the driver's event operation."""
        head = struct.pack(">HHIIIII6s16sBB", 2, flags, kind, status, reason, 0, len(data),
                           address, b"wlan0", 0, self.ifidx if ifidx is None else ifidx)
        holder = self.put(struct.pack("<Q", self.interfaces))
        self.log.clear()
        assert self.r64(BASE + self.at(0x16B8D8) + 0xA8) == BASE + self.at(0x62D70)
        self.call(0x62D70, holder, self.at_edge(bytes(10) + head + data))
        return list(self.log)

    def prepare_download(self, ram_size=0xC0000, ram_base=CHIP_RAM_BASE):
        uc = self.uc
        uc.mem_map(CHIP_RAM, 0x400000, UC_PROT_ALL)
        uc.mem_write(CHIP_RAM, b"\xEE" * 0x400000)
        self.writes = []
        uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, kind, at, size, value, _: self.writes.append((at, size)),
                           begin=CHIP_RAM, end=CHIP_RAM + 0x3FFFFF)
        self.freed = []
        self.stub(0x107990, lambda osh, n: self.alloc(n) + 5)  # a badly aligned buffer is the harder case
        self.stub(0x107A00, lambda osh, buf, n: self.freed.append((osh, buf, n & 0xFFFFFFFF)))
        self.stub(0x1079B0, lambda osh, n: self.alloc(n))
        self.stub(0x101980, lambda bus, on: 0)
        self.stub(0x108AA0, lambda sih, core: 1 if core & 0xFFFF == 0x83E else 0)
        osh, bus = self.alloc(0x40), self.alloc(0x400)
        shared = self.put(struct.pack("<Q", osh))
        self.w64(bus, shared)
        self.w32(bus + 0x48, ram_size)
        self.w32(bus + 0x4C, ram_size)
        self.w32(bus + 0x21C, ram_base)
        self.w64(bus + 0x248, CHIP_RAM)
        self.bus = bus

    def download(self):
        """Runs wlan's whole firmware loader up to the NVRAM step. Returns the chip's memory from its start."""
        self.prepare_download()
        self.run_loader(self.bus)
        return self.r(CHIP_RAM + CHIP_RAM_BASE, 0xC0000)

    def run_loader(self, bus):
        uc, sp = self.uc, STACK + STACK_SIZE - 0x800
        for i in range(31):
            uc.reg_write(X[i], 0xDEAD000000000000 + i)
        for reg, v in ((X[0], bus), (X[1], 0), (X[2], 0), (X[3], 0), (UC_ARM64_REG_SP, sp)):
            uc.reg_write(reg, v)
        stop = BASE + self.at(0x1000C8)
        uc.emu_start(BASE + self.at(0xFFCA0), stop, count=100_000_000)
        assert uc.reg_read(UC_ARM64_REG_PC) == stop, "the loader stopped early"
        assert uc.reg_read(UC_ARM64_REG_SP) == sp - self.v.loader_frame and uc.reg_read(X[19]) == bus
