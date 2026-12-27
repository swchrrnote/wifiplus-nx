#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Run the WPA3 chip code in an Arm emulator against the simulated router in router.py.

  py -3.12 chip/test/emulate.py firmware.bin chip/build/wpa3.elf

Needs the 'unicorn' package. The code runs from a patched copy of the firmware in memory. The chip's
own functions (packets, timers, crypto in ROM) are replaced by simple versions here, so this tests our
code and its use of those functions, not the functions themselves.
"""
import hashlib, hmac, os, struct, sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[2] / "tools")]
import chip_patch
import router
from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE, UC_HOOK_MEM_INVALID
from unicorn.arm_const import *

REGS = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]
SAVED = [UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10,
         UC_ARM_REG_R11]
STOP, SCRATCH, STACK_TOP = 0x700000, 0x300000, 0x5FF000
STACK_SIZE = 0x4000
SSID, OWN, AP = b"TestNetwork", bytes.fromhex("021122334455"), bytes.fromhex("06aabbccddee")
RSN = bytes.fromhex("301a0100000fac040100000fac040100000fac08cc000000000fac06")
RSN_WPA2 = bytes.fromhex("30140100000fac040100000fac040100000fac020c00")
RSNXE = bytes.fromhex("f40120")


class Chip:
    def __init__(self, firmware, elf):
        code, self.sym = chip_patch.load_elf(elf)
        self.image = chip_patch.patch(firmware, code, self.sym)
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(0, 0x100000)
        uc.mem_map(0x180000, 0xC0000)
        uc.mem_map(SCRATCH, 0x300000)
        uc.mem_map(STOP, 0x1000)
        uc.mem_write(0, b"\x70\x47" * 0x80000)  # ROM: every address just returns
        uc.mem_write(0x180000, self.image)
        uc.mem_write(STOP, b"\x70\x47" * 8)
        self.next, self.log, self.timers, self.sent, self.keys, self.events = SCRATCH, [], {}, [], {}, []
        self.now, self.sha, self.cubbies, self.modules, self.freed, self.fetches = 1000, {}, 0, {}, 0, []
        self.low = STACK_TOP
        self.stub_all()
        uc.hook_add(UC_HOOK_MEM_INVALID, self.bad_access)
        s = self.alloc
        self.pub, self.osh, self.wl, self.band = s(0x100), s(16), s(16), s(32)
        self.wlc, self.cfg, self.scb, self.iemi, self.assoc = s(0x1000), s(0x400), s(0x100), s(16), s(0x40)
        self.join_timer = s(16)
        for at, v in ((0, self.pub), (4, self.osh), (8, self.wl), (0x20, self.band), (0x26C, self.cfg),
                      (0x5CC, s(16)), (0x5F0, 36), (0x6A4, self.iemi)):
            self.w32(self.wlc + at, v)
        uc.mem_write(self.band + 8, struct.pack("<H", 11))  # 802.11ac radio
        self.w32(self.cfg, self.wlc)
        self.w32(self.cfg + 12, s(16))
        uc.mem_write(self.cfg + 0xDE, OWN)
        self.w32(self.cfg + 0x114, self.assoc)
        self.w32(self.assoc, self.join_timer)
        self.w32(self.scb + 16, self.cfg)
        uc.mem_write(self.scb + 20, AP)

    # ---- memory and calls
    def alloc(self, n):
        at, self.next = self.next, self.next + (n + 31 & ~15)
        assert self.next < STACK_TOP - STACK_SIZE, "scratch memory is full"
        return at

    def put(self, data):
        at = self.alloc(len(data))
        self.uc.mem_write(at, bytes(data))
        return at

    def r(self, at, n):
        return bytes(self.uc.mem_read(at, n))

    def r32(self, at):
        return struct.unpack("<I", self.r(at, 4))[0]

    def w32(self, at, v):
        self.uc.mem_write(at, struct.pack("<I", v & 0xFFFFFFFF))

    def arg(self, i):
        return self.uc.reg_read(REGS[i]) if i < 4 else self.r32(self.uc.reg_read(UC_ARM_REG_SP) + 4 * (i - 4))

    def bad_access(self, uc, kind, address, size, value, _):
        raise AssertionError(f"bad memory access at {address:#x} from {uc.reg_read(UC_ARM_REG_PC):#x}")

    def call(self, fn, *args, limit=0):
        """Calls fn as the firmware would, and checks it keeps the registers it must keep."""
        uc, sp = self.uc, STACK_TOP - 4 * max(0, len(args) - 4) & ~7
        depth = sp - (STACK_TOP - STACK_SIZE)
        uc.mem_write(sp - depth, b"\xA5" * depth)
        for i, a in enumerate(args):
            if i < 4:
                uc.reg_write(REGS[i], a & 0xFFFFFFFF)
            else:
                self.w32(sp + 4 * (i - 4), a)
        for i, reg in enumerate(SAVED):
            uc.reg_write(reg, 0xCAFE0000 + i)
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        uc.emu_start(self.sym.get(fn, fn) | 1 if isinstance(fn, str) else fn | 1, STOP, count=limit)
        if limit:
            return uc.reg_read(UC_ARM_REG_PC)
        assert uc.reg_read(UC_ARM_REG_SP) == sp, f"{fn}: stack pointer not restored"
        assert [uc.reg_read(r) for r in SAVED] == [0xCAFE0000 + i for i in range(8)], f"{fn}: registers changed"
        used = self.r(sp - depth, depth)
        self.low = min(self.low, STACK_TOP - len(used.lstrip(b"\xA5")))
        return uc.reg_read(UC_ARM_REG_R0)

    # ---- the chip's own functions
    def stub(self, address, fn):
        address &= ~1

        def run(uc, at, size, _):
            result = fn(*[self.arg(i) for i in range(fn.__code__.co_argcount)])
            uc.reg_write(UC_ARM_REG_R0, (result or 0) & 0xFFFFFFFF)
        self.uc.mem_write(address, b"\x70\x47")
        self.uc.hook_add(UC_HOOK_CODE, run, begin=address, end=address)

    def packet(self, data, room=0):
        """The firmware's packet header: data pointer at 8, length at 12, flags at 14."""
        pkt = self.alloc(96)
        self.uc.mem_write(pkt + 8, struct.pack("<IHH", self.put(bytes(room) + data) + room, len(data), 0))
        return pkt

    def packet_data(self, pkt):
        at, n = struct.unpack("<IH", self.r(pkt + 8, 6))
        return self.r(at, n)

    def stub_all(self):
        uc, r, w, sym = self.uc, self.r, self.uc.mem_write, self.sym
        note = lambda name, result=0: lambda: (self.log.append(name), result)[1]

        def memcmp(a, b, n):
            x, y = r(a, n) if n else b"", r(b, n) if n else b""
            return (x > y) - (x < y)

        def memcpy(d, s, n):
            if n:
                w(d, r(s, n))
            return d

        def memset(d, v, n):
            if n:
                w(d, bytes([v & 255]) * n)
            return d

        def getrand(_, buf, n):
            w(buf, os.urandom(n))

        def tsf(_, low, high):
            self.w32(low, self.now)
            self.w32(high, 0)

        def malloc(n):
            at = self.alloc(n)
            w(at, bytes(n))
            return at

        def init_timer(_, fn, arg, name):
            at = self.alloc(16)
            self.timers[at] = [None, fn, arg]
            return at

        def add_timer(_, timer, ms, periodic):
            self.timers.setdefault(timer, [None, 0, 0])[0] = ms

        def del_timer(_, timer):
            self.timers.setdefault(timer, [None, 0, 0])[0] = None
            return 1

        def get_mgmt(_, fc, da, sa, bssid, n, pbody):
            head = struct.pack("<HH", fc, 0) + r(da, 6) + r(sa, 6) + r(bssid, 6) + b"\0\0"
            pkt = self.packet(head + bytes(n))
            self.w32(pbody, self.r32(pkt + 8) + 24)
            return pkt

        def queue(wlc, pkt, qi, scb, cfg):
            assert wlc == self.wlc and scb == self.scb and cfg == self.cfg and qi == self.r32(self.wlc + 0x5CC)
            self.sent.append(("auth", self.packet_data(pkt)))
            return 1

        def eapol_get(wlc, cfg, ea, n):
            return self.packet(r(ea, 6) + OWN + b"\x88\x8e" + bytes(n - 14))

        def sendpkt(wlc, pkt, wlcif):
            self.sent.append(("eapol", self.packet_data(pkt)[14:], self.r32(pkt + 24) >> 16 & 3))

        def auth_done(cfg, status, bssid):
            self.log.append(f"auth_complete {status}")

        def plumb_tk(wlc, cfg, tk, n, cipher, ea):
            assert n == 16 and cipher == 4 and r(ea, 6) == AP
            self.keys["tk"] = r(tk, 16)

        def plumb_gtk(wlc, cfg, key, n, index, cipher):
            assert n == 16 and cipher == 4 and index == 1
            self.keys["gtk"] = r(key, 16)

        def igtk(mfp, cfg, n, key_id, ipn, key):
            assert n == 16 and key_id == 4 and mfp
            self.keys["igtk"] = r(key, 16)

        def event(wlc, cfg, kind, ea, result, reason, akm, data, n):
            self.events.append((kind, result, reason))

        def register(pub, iovars, name, ctx, doiovar, watchdog, up, down):
            self.modules[r(name, 12).split(b"\0")[0].decode()] = (iovars, ctx, doiovar, down)

        def cubby(wlc, n):
            self.cubbies += n
            return 0x40

        def element(iemi, frames, tag, calc, build, ctx):
            assert iemi == self.iemi and frames == 5
            self.rsnxe = (calc, build, ctx)

        def free(osh, pkt, send):
            self.freed += 1

        def sha_init(c):
            self.sha[c] = hashlib.sha256()

        def sha_update(c, d, n):
            self.sha[c].update(r(d, n) if n else b"")

        def sha_final(o, c):
            w(o, self.sha.pop(c).digest())

        def sha(d, n, o):
            w(o, hashlib.sha256(r(d, n)).digest())

        def kdf(key, kn, prefix, pn, data, dn, o, n):
            w(o, router.kdf(r(key, kn), r(prefix, pn), r(data, dn), n * 8))

        def sha1(d, n, key, kn, o):
            w(o, hmac.new(r(key, kn), r(d, n), hashlib.sha1).digest())

        def passhash(ph, iters):
            pw, pn, ssid, sn = struct.unpack("<IIII", r(ph + 64, 16))
            w(ph + 24, hashlib.pbkdf2_hmac("sha1", r(pw, pn), r(ssid, sn), 4096, 40))
            return 0

        def ptk_context(aa, spa, an, sn):
            a, b, c, d = r(aa, 6), r(spa, 6), r(an, 32), r(sn, 32)
            return min(a, b) + max(a, b) + min(c, d) + max(c, d)

        def ptk256(aa, spa, an, sn, pmk, pn, o, n):
            w(o, router.kdf(r(pmk, pn), b"Pairwise key expansion", ptk_context(aa, spa, an, sn), n * 8))

        def ptk1(aa, spa, an, sn, pmk, pn, o, n):
            c = b"Pairwise key expansion\0" + ptk_context(aa, spa, an, sn)
            w(o, b"".join(hmac.new(r(pmk, pn), c + bytes([i]), hashlib.sha1).digest() for i in range(4))[:n])

        def find_kde(buf, n, kind):
            d, at = r(buf, n), 0
            while at + 6 <= n and d[at] == 0xDD and d[at + 1]:
                if d[at + 2:at + 6] == b"\x00\x0f\xac" + bytes([kind & 255]):
                    return buf + at
                at += 2 + d[at + 1]
            return 0

        def cmac(d, n, key, kn, o):
            w(o, router.cmac(r(key, 16), r(d, n)))

        def unwrap(kn, kek, n, d, o):
            plain = router.unwrap(r(kek, 16), r(d, n))
            if plain is None:
                return 1
            w(o, plain)

        def fetch(request):
            self.fetches.append(request)

        def heap(begin, end, end2):
            self.heap = (begin, end, end2)

        rom = "switch_a3_rom_"
        for name, fn in {
            rom + "memcmp": memcmp, rom + "memcpy": memcpy, rom + "memset": memset, rom + "getrand": getrand,
            rom + "sha256": sha, rom + "sha256_init": sha_init, rom + "sha256_update": sha_update,
            rom + "sha256_final": sha_final, rom + "kdf_sha256": kdf, rom + "hmac_sha1": sha1,
            rom + "do_passhash": passhash, rom + "wpa_calc_ptk_sha256": ptk256, rom + "wpa_calc_ptk": ptk1,
            rom + "wpa_find_kde": find_kde, rom + "aes_cmac": cmac, rom + "aes_unwrap": unwrap,
            "switch_a3_tsf_read": tsf, "switch_a3_malloc_zero": malloc, "switch_a3_free": note("free"),
            "switch_a3_wl_init_timer": init_timer, "switch_a3_wl_add_timer": add_timer,
            "switch_a3_wl_del_timer": del_timer, "switch_a3_frame_get_mgmt": get_mgmt,
            "switch_a3_queue_80211_frag": queue, "switch_a3_eapol_pktget": eapol_get, "switch_a3_sendpkt": sendpkt,
            "switch_a3_auth_complete": auth_done, "switch_a3_wpa_plumb_tk": plumb_tk,
            "switch_a3_wpa_plumb_gtk": plumb_gtk, "switch_a3_mfp_igtk_update": igtk,
            "switch_a3_bss_mac_event": event, "switch_a3_mfp_module_register": register,
            "switch_a3_bsscfg_cubby_reserve": cubby, "switch_a3_scb_cubby_reserve": cubby,
            "switch_a3_iem_add_build_fn_mft": element, "switch_a3_sec_pktfree": free, "switch_a3_packet_fetch": fetch,
            "switch_a3_orig_sendauth": note("original sendauth", 0x1111),
            "switch_a3_orig_rx_eapol": note("original eapol", 0x2222),
            "switch_a3_rx_original": note("original receive", 0x3333),
            "switch_a3_orig_rsn_calc": note("original rsn size", 22),
            "switch_a3_orig_rsn_build": note("original rsn build"),
            "switch_a3_orig_rsn_parse": note("original rsn parse"),
        }.items():
            if name in sym:
                self.stub(sym[name], fn)
        self.stub(0x1DFB9C, heap)
        self.stub(0x1E7A28, note("original early attach", 0x4444))

    # ---- what the firmware and console do
    def start(self):
        self.call("wpa3_heap_init", 0x20E670, 0x23DF6C, 0x23DF6C)
        assert self.call("wpa3_early_attach", self.wlc) == 0x4444
        self.attach(self.wlc)

    def attach(self, wlc):
        """Runs the attach hook as the firmware reaches it, including Nintendo's own last instruction."""
        uc, sp = self.uc, STACK_TOP - 256
        uc.mem_write(sp + 68, struct.pack("<9I", *[0xBEEF0000 + i for i in range(8)], STOP | 1))
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_R4, wlc)
        uc.emu_start(self.sym["wpa3_attach"] | 1, STOP)
        assert uc.reg_read(UC_ARM_REG_R0) == wlc and uc.reg_read(UC_ARM_REG_SP) == sp + 68 + 36
        assert [uc.reg_read(r) for r in SAVED] == [0xBEEF0000 + i for i in range(8)]

    def iovar(self, action, data):
        _, ctx, doiovar, _ = self.modules["nx_wpa3"]
        buf = self.put(data)
        rc = self.call(doiovar, ctx, 0, action, 0, 0, 0, buf, len(data), 0, 0)
        return struct.unpack("<i", struct.pack("<I", rc))[0], self.r(buf, len(data))

    def configure(self, akm=8, password=b"", h2e=False, op=1):
        rsn = RSN if akm == 8 else RSN_WPA2
        flags = (6 if akm == 8 else 0) | (8 if h2e else 0)
        cfg = struct.pack("<IHHBBBBBBBB8x32s64s64s8s", 0x43455353, 1, 192, op, akm, flags, len(SSID), len(password),
                          len(rsn), 3 if akm == 8 else 0, 0, SSID, password, rsn, RSNXE if akm == 8 else b"")
        assert len(cfg) == 192
        return self.iovar(1, cfg)[0]

    def status(self):
        rc, d = self.iovar(0, bytes(32))
        assert rc == 0
        return struct.unpack("<IHH8B4I", d)

    def begin_auth(self):
        return self.call("switch_a3_auth_tx_hook", self.cfg, self.put(AP), 0, self.scb, 0, 1, 0, 0, 0, 0)

    def tick(self):
        """Lets the next of our timers fire. Returns False if none is set."""
        ready = [(t[0], at) for at, t in self.timers.items() if t[0] is not None and t[1]]
        if not ready:
            return False
        ms, at = min(ready)
        self.now += ms * 1000
        self.timers[at][0] = None
        self.call(self.timers[at][1], self.timers[at][2])
        return True

    def run_until(self, done, limit=4000):
        for _ in range(limit):
            if done():
                return True
            if not self.tick():
                return bool(done())
        return False

    def receive(self, body, split=False, sender=AP, to=OWN, fc=0x00B0):
        """Delivers a management frame. split: the chip keeps only the start, the rest sits in console memory."""
        frame = struct.pack("<HH", fc, 0) + to + sender + sender + b"\0\0" + body + b"\xFC\xFC\xFC\xFC"
        status = bytearray(36)
        local = frame[:26] if split else frame
        pkt = self.packet(bytes(status) + bytes(6) + local)
        if split:
            self.uc.mem_write(pkt + 14, struct.pack("<H", 0x2000))
            self.uc.mem_write(pkt + 80, struct.pack("<H", len(frame) - 26))
        self.call("switch_a3_rx_entry", self.wlc, pkt)
        for request in self.fetches:
            original, room, _, callback, context = struct.unpack("<IHhII", self.r(request, 16))
            whole = self.packet(frame[26:], room)
            self.call(callback, whole, original, context, 0)
        self.fetches.clear()

    def eapol(self, frame):
        body = b"\xaa\xaa\x03\x00\x00\x00\x88\x8e" + frame
        pkt = self.packet(body)
        info = self.alloc(64)
        self.w32(info + 4, self.r32(pkt + 8))
        self.w32(info + 8, len(body))
        self.w32(info + 20, pkt)
        self.uc.mem_write(info + 28, struct.pack("<H", 0x0208))
        return self.call("switch_a3_eapol_rx_hook", self.wlc, self.scb, info)

    def element(self, size_fn, build_fn, ctx=0):
        n = self.call(size_fn, ctx, self.alloc(64))
        data, buf = self.alloc(64), self.alloc(128)
        self.w32(data + 24, buf)
        self.w32(data + 28, n)
        assert self.call(build_fn, ctx, data) == 0
        return self.r(buf, n) if n else b""


# ---- tests -----------------------------------------------------------------------------------
def auth_body(frame):
    """Splits a sent authentication frame and checks its header."""
    assert frame[:2] == b"\xb0\x00" and frame[4:22] == AP + OWN + AP
    alg, seq, status = struct.unpack("<HHH", frame[24:30])
    assert alg == 3, "not a WPA3 authentication frame"
    return seq, status, frame[30:]


def sae(chip, password, h2e=False, split=False, token=None):
    """Plays the router for the WPA3 handshake. Returns the router's state."""
    assert chip.begin_auth() == 0
    assert chip.run_until(lambda: chip.sent), "no commit was sent"
    seq, status, body = auth_body(chip.sent.pop()[1])
    assert seq == 1 and status == (126 if h2e else 0)
    if token:
        container = b"\xff" + bytes([len(token) + 1, 93]) + token
        chip.receive(struct.pack("<HHH", 3, 1, 76) + b"\x13\x00" + (container if h2e else token), split)
        assert chip.run_until(lambda: chip.sent), "no answer to the token request"
        seq, status, again = auth_body(chip.sent.pop()[1])
        expected = body + container if h2e else body[:2] + token + body[2:]
        assert again == expected, "the token was not returned correctly"
    ap = router.Sae(password, SSID, AP, OWN, h2e)
    ap.peer(body)
    chip.receive(struct.pack("<HHH", 3, 1, 126 if h2e else 0) + ap.commit(), split)
    assert chip.run_until(lambda: chip.sent), "no confirm was sent"
    seq, status, body = auth_body(chip.sent.pop()[1])
    assert seq == 2 and status == 0
    ap.accepted = ap.check(body)
    chip.receive(struct.pack("<HHH", 3, 2, 0) + ap.confirm(), split)
    chip.run_until(lambda: any(x.startswith("auth_complete") for x in chip.log))
    return ap


def four_way(chip, akm, pmk, element):
    """Plays the router for the key exchange, checks every key, then changes the group keys."""
    ap = router.FourWay(akm, pmk, AP, OWN)
    assert chip.eapol(ap.m1()) == 1
    kind, m2, exempt = chip.sent.pop()
    if ap.on_m2(m2) != element:
        return None
    assert exempt == 1, "message 2 must be sent unencrypted"
    assert chip.eapol(ap.m3()) == 1
    assert ap.on_ack(chip.sent.pop()[1]), "message 4 is wrong"
    assert chip.keys["tk"] == ap.tk and chip.keys["gtk"] == ap.gtk
    assert akm != 8 or chip.keys["igtk"] == ap.igtk
    assert chip.events[-1] == (46, 0, 0), "success was not reported"
    assert chip.eapol(ap.group()) == 1
    assert ap.on_ack(chip.sent.pop()[1]) and chip.keys["gtk"] == ap.gtk, "group key change failed"
    assert akm != 8 or chip.keys["igtk"] == ap.igtk
    return ap


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    firmware = open(sys.argv[1], "rb").read()
    new = lambda: Chip(firmware, sys.argv[2])
    results, deepest, PASSWORD = [], [0], b"correct horse battery"

    def started():
        chip = new()
        chip.start()
        return chip

    def startup():
        chip = started()
        assert chip.heap == (chip.sym["wpa3_island_end"], 0x23DF6C, 0x23DF6C)
        assert "original early attach" in chip.log and set(chip.modules) == {"mfp", "nx_wpa3"}
        s = chip.status()
        assert s[0] == 0x43455353 and s[3:5] == (1, 1), "protected frames or RSNXE not ready"
        new().attach(0)  # the firmware's own attach failed: we must do nothing
        chip = new()
        at = chip.call("wpa3_heap_init", 0x20E000, 0x23DF6C, 0x23DF6C, limit=200)
        assert chip.sym["wpa3_heap_init"] <= at < chip.sym["wpa3_early_attach"] and not hasattr(chip, "heap")
        return chip

    def untouched():
        """Not configured, or cleared again: everything goes to Nintendo's functions."""
        chip = started()
        for again in range(2):
            chip.log.clear()
            assert chip.begin_auth() == 0x1111
            chip.receive(struct.pack("<HHH", 0, 2, 0))
            assert chip.eapol(router.FourWay(2, bytes(32), AP, OWN).m1()) == 0x2222
            assert chip.call("switch_a3_rsn_calc_hook", 0, 0) == 22
            chip.call("switch_a3_rsn_build_hook", 0, 0)
            chip.call("switch_a3_rsn_parse_hook", 0, 0)
            assert chip.log == ["original sendauth", "original receive", "original eapol", "original rsn size",
                                "original rsn build", "original rsn parse"], chip.log
            assert chip.element(*chip.rsnxe) == b"" and not chip.sent and not chip.keys and not chip.events
            assert not any(t[0] for t in chip.timers.values()), "a timer is running"
            if not again:
                assert chip.configure(password=PASSWORD) == 0
                assert chip.configure(op=0) == 0
        return chip

    def connect(h2e=False, split=False, token=None):
        def run():
            chip = started()
            assert chip.configure(password=PASSWORD, h2e=h2e) == 0
            ap = sae(chip, PASSWORD, h2e, split, token)
            assert ap.accepted, "the router rejected our confirm"
            assert "auth_complete 0" in chip.log and "original sendauth" not in chip.log
            assert chip.element("switch_a3_rsn_calc_hook", "switch_a3_rsn_build_hook") == RSN
            assert chip.element(*chip.rsnxe) == (RSNXE if h2e else b"")
            assert four_way(chip, 8, ap.pmk, RSN + (RSNXE if h2e else b"")), "key exchange failed"
            # Reconnect, as after sleep without a firmware restart: the saved session is offered.
            assert chip.configure(password=PASSWORD, h2e=h2e) == 0
            assert chip.begin_auth() == 0x1111, "the saved session was not used"
            offered = chip.element("switch_a3_rsn_calc_hook", "switch_a3_rsn_build_hook")
            assert ap.pmkid in offered and four_way(chip, 8, ap.pmk, offered + (RSNXE if h2e else b""))
            return chip
        return run

    def wrong(h2e):
        def run():
            chip = started()
            assert chip.configure(password=b"wrong password", h2e=h2e) == 0
            ap = sae(chip, PASSWORD, h2e)
            assert not ap.accepted, "the router accepted a wrong password"
            assert "auth_complete 1" in chip.log and chip.events == [(46, 1, 14)] and not chip.keys
            return chip
        return run

    def silent():
        chip = started()
        assert chip.configure(password=PASSWORD) == 0 and chip.begin_auth() == 0
        begin = chip.now
        chip.run_until(lambda: "auth_complete 1" in chip.log)
        assert chip.events == [(46, 1, 15)] and not chip.keys
        assert 3.9e6 < chip.now - begin < 4.2e6, "wrong time limit"
        assert 2 <= len(chip.sent) <= 5, "wrong number of attempts"
        assert not any(t[0] for t in chip.timers.values() if t[1])
        return chip

    def hostile():
        """Broken or foreign replies must not crash it, be accepted, or stop the real handshake."""
        chip = started()
        assert chip.configure(password=PASSWORD) == 0 and chip.begin_auth() == 0
        assert chip.run_until(lambda: chip.sent)
        body = auth_body(chip.sent.pop()[1])[2]
        head = struct.pack("<HHH", 3, 1, 0)
        chip.log.clear()
        chip.receive(head + body, sender=bytes.fromhex("0a0000000001"))  # another router
        chip.receive(struct.pack("<HHH", 0, 2, 0))  # an ordinary login reply
        assert chip.log == ["original receive"] * 2, chip.log
        chip.receive(head + body)  # our own commit sent back
        assert not any(x.startswith("auth_complete") for x in chip.log)
        ap = router.Sae(PASSWORD, SSID, AP, OWN, False)
        ap.peer(body)
        chip.receive(head + ap.commit())
        assert chip.run_until(lambda: chip.sent)
        ap.accepted = ap.check(auth_body(chip.sent.pop()[1])[2])
        chip.receive(struct.pack("<HHH", 3, 2, 0) + ap.confirm())
        assert ap.accepted and "auth_complete 0" in chip.log
        for label, junk in (("empty", b""), ("group", b"\x14\x00" + bytes(96)), ("short", b"\x13\x00" + bytes(40)),
                            ("zero", b"\x13\x00" + bytes(96)), ("off curve", b"\x13\x00" + b"\x01" * 96)):
            chip = started()
            assert chip.configure(password=PASSWORD) == 0 and chip.begin_auth() == 0
            assert chip.run_until(lambda: chip.sent)
            chip.sent.clear()
            chip.receive(head + junk)
            chip.run_until(lambda: any(x.startswith("auth_complete") for x in chip.log))
            assert "auth_complete 0" not in chip.log and not chip.keys, label
            assert not [s for s in chip.sent if auth_body(s[1])[0] == 2], f"{label}: confirm was sent"
        return chip

    def settings():
        chip = started()
        good = bytearray(192)
        assert chip.iovar(1, bytes(good))[0] == -2 and chip.iovar(1, bytes(100))[0] == -14
        assert chip.iovar(0, bytes(8))[0] == -14 and chip.iovar(2, bytes(192))[0] == -23
        assert chip.configure(password=b"") == -2 and chip.configure(akm=5, password=PASSWORD) == -2
        assert chip.begin_auth() == 0x1111, "a refused setting must leave it off"
        return chip

    def wpa2():
        chip = started()
        assert chip.configure(akm=2, password=PASSWORD) == 0
        assert chip.begin_auth() == 0x1111
        pmk = hashlib.pbkdf2_hmac("sha1", PASSWORD, SSID, 4096, 32)
        assert four_way(chip, 2, pmk, RSN_WPA2)
        chip = started()
        assert chip.configure(akm=2, password=b"wrong password") == 0
        assert four_way(chip, 2, pmk, RSN_WPA2) is None and not chip.keys
        return chip

    tests = [
        ("Start-up, and both failure cases", startup),
        ("Off or cleared: all calls go to Nintendo's code", untouched),
        ("Settings: bad input is refused", settings),
        ("WPA3 connect, reconnect, key change (older method)", connect()),
        ("WPA3 connect, reconnect, key change (newer method, H2E)", connect(h2e=True)),
        ("WPA3 with replies split between chip and console", connect(split=True)),
        ("WPA3 when a busy router asks for a token", connect(token=b"0123456789abcdef")),
        ("The same with H2E", connect(h2e=True, token=b"0123456789abcdef")),
        ("Wrong password", wrong(False)),
        ("Wrong password, H2E", wrong(True)),
        ("Router never answers", silent),
        ("Broken and foreign replies", hostile),
        ("Key exchange on the chip for WPA2 (not planned for use)", wpa2),
    ]
    bad = [n for n, ok in router.selftest().items() if not ok]
    if bad:
        sys.exit(f"The simulated router is wrong: {bad}")
    print("simulated router matches the published values")
    failed = 0
    for name, fn in tests:
        try:
            chip = fn()
            deepest[0] = max(deepest[0], STACK_TOP - chip.low)
            print("ok  ", name, flush=True)
        except (AssertionError, UcError, ValueError) as e:
            failed += 1
            print("FAIL", name, "-", e or type(e).__name__, flush=True)
    print(f"deepest stack use {deepest[0]} bytes")
    sys.exit(f"{failed} failed" if failed else 0)


if __name__ == "__main__":
    main()
