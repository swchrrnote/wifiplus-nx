#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Run Nintendo's real wlan module, patched, together with our module in an Arm emulator and test every hook.

  py -3.12 driver/test/emulate.py main driver/build/subsdk0.elf chip/build/wpa3.elf

"main" is the compressed file from your own console. Needs the 'unicorn' package. The tests run in up to four processes.
It is patched twice, without and with --channels-149. Requests to the chip, memory
allocation and a few supplicant functions are replaced by simple versions (see wlan.py). Where it matters, the same
steps also run on the unpatched module and must give the same result.
"""
import contextlib, copy, hashlib, io, os, random, struct, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[2] / "tools")]
import channel_patch, channels, chip_patch, places, wlan_patch
from unicorn import UcError
from wlan import BASE, CHIP_RAM, CHIP_RAM_BASE, MAIN_SIZE, STACK, X, Wlan, sec_status, signed

SSID, PASSWORD = b"TestNetwork", b"correct horse battery"
FIRMWARE_SIZE = wlan_patch.FIRMWARE_SIZE
SECURED = struct.pack("<IBBBB4I", 0x50555353, 8, 0, 1, 0, 1, 2, 3, 4)
OWN_IE = bytes.fromhex("30140100000fac040100000fac040100000fac020000")


def suites(*numbers):
    return struct.pack("<H", len(numbers)) + b"".join(b"\x00\x0f\xac" + bytes([n]) for n in numbers)


def rsn(methods, capabilities=0xC0, group=4, ciphers=(4,), rest=b"\0\0" + b"\x00\x0f\xac\x06", version=1):
    body = struct.pack("<H", version) + b"\x00\x0f\xac" + bytes([group]) + suites(*ciphers) + suites(*methods)
    if capabilities is not None:
        body += struct.pack("<H", capabilities) + rest
    return bytes([0x30, len(body)]) + body


WPA2, MIXED, WPA3, WPA3_FT = rsn([2], 0, rest=b""), rsn([2, 8], 0x80), rsn([8]), rsn([8, 9])
RATES, VENDOR = bytes.fromhex("01088284 8b960c121824"), bytes.fromhex("dd0700 50f2020101 00")
H2E, HNP_ONLY = bytes.fromhex("f40120"), bytes.fromhex("f40102")
WEP_KEY = bytes.fromhex("1122334455")
# Where main calls the security details parser: the four station side places, and the two used while hosting
PARSER_CALLS, HOSTED_CALLS = (0x2A68C, 0x2A768, 0x3E7A8, 0x34CB0), (0x96070, 0x961B0)
NOT_READY = dict(ready=False)
# The nine firmware bytes of --channels-149, as offsets in main
CHANNEL_BYTES = [0x1D177D, 0x1D177E, 0x1D177F, 0x1D1BEC, 0x1D1BF1, 0x1D1BF6, 0x1D24FE, 0x1D2503, 0x1D2507]
HOST_SITE = wlan_patch.CHANNEL_HOOKS[0][0]


def model_wpa3_only(ie):
    """What our code must recognise, written independently of rsn.c."""
    try:
        if ie[0] != 0x30 or len(ie) < ie[1] + 2:
            return False
        b = ie[2:2 + ie[1]]

        def take(n):
            nonlocal b
            if len(b) < n:
                raise ValueError
            piece, b = b[:n], b[n:]
            return piece

        def many():
            n = int.from_bytes(take(2), "little")
            if n == 0:
                raise ValueError
            raw = take(4 * n)
            return [raw[i:i + 4] for i in range(0, 4 * n, 4)]
        ok = lambda n: b"\x00\x0f\xac" + bytes([n])
        if take(2) != b"\1\0" or take(4) != ok(4) or ok(4) not in many():
            return False
        methods = many()
        if len(b) >= 4:
            take(2)
            take(16 * int.from_bytes(take(2), "little"))
            if len(b) >= 4 and b[:4] != ok(6):
                return False
        return ok(8) in methods and ok(2) not in methods and ok(6) not in methods
    except (ValueError, IndexError):
        return False


def model_disguise(ie):
    at = 8
    at += 2 + 4 * int.from_bytes(ie[at:at + 2], "little")
    n = int.from_bytes(ie[at:at + 2], "little")
    out = bytearray(ie)
    for i in range(at + 2, at + 2 + 4 * n, 4):
        if ie[i:i + 4] == b"\x00\x0f\xac\x08":
            out[i + 3] = 2
    at += 2 + 4 * n
    if at + 2 <= ie[1] + 2:
        out[at] &= 0x3F
    return bytes(out)


def model_scan(data):
    out, at = bytearray(data), 0
    while len(data) - at >= 2 and data[at + 1] + 2 <= len(data) - at:
        ie = data[at:at + 2 + data[at + 1]]
        if model_wpa3_only(ie):
            out[at:at + len(ie)] = model_disguise(ie)
        at += len(ie)
    return bytes(out)


def frequency(band, channel):
    """What the original makes of a band number and a channel, written from its code at 0xb1130."""
    if not channel:
        return 0
    kind = {2400: 0, 5000: 1, 6000: 2}.get(band, 4)
    if channel <= 13 and kind in (0, 4):
        return 2407 + 5 * channel
    if kind in (1, 4) and 36 <= channel <= 165:
        return 5000 + 5 * channel
    return 5950 + 5 * channel if kind == 2 and channel <= 233 and channel % 2 else 0


def damaged(rng, ie):
    """A random change: flipped bytes, a wrong length, cut short, or noise."""
    ie = bytearray(ie)
    for _ in range(rng.choice((0, 1, 1, 2, 4))):
        ie[rng.randrange(len(ie))] = rng.choice((0, 1, 2, 4, 6, 8, 0x30, 0xFF, rng.randrange(256)))
    kind = rng.randrange(6)
    if kind == 0:
        ie = ie[:rng.randrange(1, len(ie) + 1)]
    elif kind == 1:
        ie = ie[:rng.randrange(2, len(ie) + 1)]
        ie[1] = len(ie) - 2
    elif kind == 2:
        ie += rng.randbytes(rng.randrange(20))
        ie[1] = len(ie) - 2
    return bytes(ie)


class Tests:
    def __init__(self, main, patched, subsdk0, chip_elf, on):
        self.original, self.patched, self.subsdk0, self.chip_elf = main, patched, subsdk0, chip_elf
        self.on = on  # (main, subsdk0) made with --channels-149
        _, segments, _ = wlan_patch.read_nso(main)
        at = wlan_patch.FIRMWARE - segments[2][0]
        self.firmware = segments[2][1][at:at + FIRMWARE_SIZE]
        self.deepest = {}

    # ---- set-up
    def at(self, address):
        """A place in main, given as the one of 20.3.0."""
        v = places.VERSIONS[self.original[0x40:0x54].hex()]
        return address if v.places is None else v.places[address]

    def original_at(self, address):
        return wlan_patch.read_nso(self.original)[1][0][1][address:address + 4]

    def changed(self, address, data, old=None):
        """The module that holds this address, with other bytes there: {its name in this object: the NSO file}."""
        name, base = ("subsdk0", MAIN_SIZE) if address >= MAIN_SIZE else ("patched", 0)
        return {name: self.change(getattr(self, name), address - base, data, old)}

    @staticmethod
    def change(nso, address, data, old=None):
        header, segments, zeroed = wlan_patch.read_nso(nso)
        out, done = [], 0
        for at, d in segments:
            if at <= address < at + len(d):
                place, done = address - at, done + 1
                assert old is None or d[place:place + len(old)] == old
                d = d[:place] + data + d[place + len(data):]
            out.append((at, d))
        assert done == 1
        return wlan_patch.write_nso(header, out, zeroed, b"wlan\0")

    def our_code(self):
        """(address, bytes) of our code"""
        return MAIN_SIZE, wlan_patch.read_nso(self.subsdk0)[1][0][1]

    def new(self, ready=True, ifidx=0):
        w = Wlan(self.patched, self.subsdk0)
        w.objects(ifidx)
        if ready:
            w.memory = w.download()
        return w

    def stock(self, ifidx=0):
        w = Wlan(self.original)
        w.objects(ifidx)
        return w

    def join(self, w, elements, password=PASSWORD, ssid=SSID, own=OWN_IE, wep_key=None):
        bss = w.bss(RATES + elements, ssid)
        return w.associate(bss, w.network(ssid, password), own, wep_key)

    def in_use(self, w):
        """Asks through the sleep hook: 1 if a WPA3 connection turns wake-on-WLAN off, with that setting on."""
        w.w(BASE + w.at(0x2422C8) + 5, b"\1")
        answer = w.run(0xE4618, 0xE4624)
        assert answer & 0xFFFFFFFF in (0, 1)
        assert [w.uc.reg_read(X[i]) for i in range(19, 30)] == [0xDEAD000000000000 + i for i in range(19, 30)]
        return 1 - (answer & 1)

    # ---- start-up and firmware
    def start_up(self):
        w, s = Wlan(self.patched, self.subsdk0), Wlan(self.original)
        assert w.modules == [0, MAIN_SIZE], f"wlan found these modules: {w.modules}"
        assert s.modules == [0]
        # Relocated data must be the same, apart from the firmware and the start-up code's own module list.
        a, b = bytearray(w.r(BASE + 0x168000, 0x9DF40)), s.r(BASE + 0x168000, 0x9DF40)
        for site, *_ in chip_patch.HOOKS:
            at = wlan_patch.FIRMWARE - 0x168000 + site - chip_patch.BASE
            a[at:at + 4] = b[at:at + 4]
        assert bytes(a) == b
        # The memory after main is where start-up arguments could be. wlan looks for them only in writable memory.
        assert [r[3] for r in w.regions if r[0] == BASE + MAIN_SIZE] == [5]

    def no_float(self):
        """No instruction in our module may use the floating point registers."""
        begin, code = self.our_code()
        for i, (word,) in enumerate(struct.iter_unpack("<I", code[:len(code) & ~3])):
            group = word >> 25 & 15
            assert group & 7 != 7 and not (group & 5 == 4 and word >> 26 & 1), f"at {begin + 4 * i:#x}"

    def firmware_load(self):
        code, symbols = chip_patch.load_elf(self.chip_elf)
        want = chip_patch.patch(self.firmware, code, symbols)
        w, s = self.new(), self.stock()
        plain = s.download()
        assert w.memory[:len(want)] == want, "chip memory differs from chip_patch.py's output"
        assert set(w.memory[len(want):]) == {0xEE}, "wrote past the end"
        assert plain[:FIRMWARE_SIZE] == self.firmware and set(plain[FIRMWARE_SIZE:]) == {0xEE}
        done = CHIP_RAM + CHIP_RAM_BASE
        for at, size in w.writes:
            assert at == done and (size == 1 or size == 8 and at % 8 == 0), "out of order or misaligned write"
            done += size
        assert done == CHIP_RAM + CHIP_RAM_BASE + len(want)
        assert w.freed == s.freed and w.freed[-1][2] == 0x820, "the buffer must still be freed"

    def firmware_whole(self):
        """The loader from start to end, and its failure if the chip's memory isn't what our code was made for."""
        w, s = self.new(ready=False), self.stock()
        for x in (w, s):
            x.prepare_download()
            assert signed(x.call(0xFFCA0, x.bus, 0, 0, 0)) == 0
        code = len(chip_patch.load_elf(self.chip_elf)[0]) + 3
        a, b = (x.r(CHIP_RAM + CHIP_RAM_BASE + FIRMWARE_SIZE + code, 0xC0000 - FIRMWARE_SIZE - code) for x in (w, s))
        assert a == b, "memory after our code differs"
        limit = FIRMWARE_SIZE + code + 0x1000
        for size, base, fits in ((limit, CHIP_RAM_BASE, True), (limit - 1, CHIP_RAM_BASE, False),
                                 (FIRMWARE_SIZE, CHIP_RAM_BASE, False), (0xC0000, 0x170000, False)):
            w = self.new()
            w.uc.mem_unmap(CHIP_RAM, 0x400000)
            w.prepare_download(size, base)
            if fits:
                w.run_loader(w.bus)
                continue
            assert signed(w.call(0xFFCA0, w.bus, 0, 0, 0)) == w.v.load_error, "must fail as other errors in the loader do"
            assert len(w.freed) == 2 and w.freed[-1][2] == 0x820, "the buffer must be freed"
            assert max(at + n for at, n in w.writes) == CHIP_RAM + base + FIRMWARE_SIZE, "nothing more may be written"
            w.out = w.alloc(0x40)
            assert struct.unpack_from("<I", self.parse(w, 0x34CA0, WPA3)[1], 0x14)[0] == 0, "WPA3 must be off"

    def patch_tool(self):
        """The patch tool must refuse anything it does not know."""
        header, segments, zeroed = wlan_patch.read_nso(self.original)
        driver, symbols = wlan_patch.load_driver(self.driver_elf)

        def refused(fn, *args):
            try:
                fn(*args)
            except (wlan_patch.Refused, ValueError):
                return True
        assert not refused(wlan_patch.patch_main, segments, driver, symbols, self.chip_elf)
        for site, *_ in wlan_patch.HOOKS:
            text = bytearray(segments[0][1])
            text[site] ^= 1
            assert refused(wlan_patch.patch_main, [(0, bytes(text))] + segments[1:], driver, symbols, self.chip_elf)
        for name in ("chip_code", "wlan_receive_eapol"):
            changed = [(at, bytearray(data)) for at, data in driver]
            for at, data in changed:
                if at <= symbols[name] < at + len(data):
                    data[symbols[name] - at + 5] ^= 1
            assert refused(wlan_patch.patch_main, segments, changed, symbols, self.chip_elf), name
        for cut in (0, 0x50, 0x100, 0x5000, len(self.original) - 1):
            assert refused(wlan_patch.read_nso, self.original[:cut]), cut
        damaged_file = bytearray(self.original)
        damaged_file[0x9000] ^= 0x10
        assert refused(wlan_patch.read_nso, bytes(damaged_file))
        new, changes = wlan_patch.patch_main(segments, driver, symbols, self.chip_elf)
        assert refused(wlan_patch.check_changes, segments, new, changes[1:]), "unlisted change not found"
        for nso, base in ((self.patched, header), (self.subsdk0, None)):  # as Atmosphere's loader checks them
            at = [struct.unpack_from("<3I", nso, 0x10 + 16 * i) for i in range(3)]
            assert struct.unpack_from("<I", nso, 12)[0] == 0x38 and at[0][1] == 0
            assert all(a % 0x1000 == 0 for _, a, _ in at)
            assert at[0][2] <= at[1][1] and at[1][1] + at[1][2] <= at[2][1]
            assert base is None or nso[0x40:0x60] == base[0x40:0x60]

    def pair_id(self):
        """Both files of one run carry the same id, and another build of our module gives another one."""
        def read(main, ours):
            ids = main[0x6C:0x7C], ours[0x6C:0x7C]
            assert ids[0] == ids[1] != bytes(16)
            data = [d for nso in (main, ours) for _, d in wlan_patch.read_nso(nso)[1]]
            assert ids[0] == hashlib.sha256(b"".join(data)).digest()[:16]
            assert not any(main[0x7C:0x88]) and not any(ours[0x7C:0x88]), "wrote more than the id"
            return ids[0]
        first = read(self.patched, self.subsdk0)
        other = Path(self.driver_elf).read_bytes()
        assert other.count(b"nx-wlan-wpa3") >= 1
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "other.elf")
            Path(path).write_bytes(other.replace(b"nx-wlan-wpa3", b"nx-wlan-wpaX", 1))
            files = wlan_patch.run(self.main_path, path, self.chip_elf, say=lambda *_: None)
        assert read(files["main"], files["subsdk0"]) != first

    def tool(self, *args):
        """Runs the patch tool as from the command line. Returns what it stopped with, or None."""
        argv, sys.argv = sys.argv, ["wlan_patch.py", *args]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                wlan_patch.main()
        except SystemExit as e:
            return str(e)
        finally:
            sys.argv = argv

    def patch_files(self):
        """Both files or neither, nothing overwritten, and a damaged ELF gives one line."""
        files = {"main": b"first", "subsdk0": b"second"}
        with tempfile.TemporaryDirectory() as top:
            out = os.path.join(top, "out")
            wlan_patch.write_files(out, files)
            assert sorted(os.listdir(out)) == ["main", "subsdk0"] and Path(out, "subsdk0").read_bytes() == b"second"
            for present in ("main", "subsdk0"):
                out = os.path.join(top, present)
                os.mkdir(out)
                Path(out, present).write_bytes(b"old")
                try:
                    wlan_patch.write_files(out, files)
                    raise AssertionError("overwrote a file")
                except (wlan_patch.Refused, OSError):
                    pass
                assert os.listdir(out) == [present] and Path(out, present).read_bytes() == b"old"

            def full_disk(path, mode):
                f = open(path, mode)
                if os.path.basename(path).startswith("subsdk0"):
                    write = f.write

                    def fail(data):
                        write(data[:3])
                        raise OSError("disk full")
                    f.write = fail
                return f
            rename = os.rename

            def fails_second(a, b):
                if b.endswith("subsdk0"):
                    raise OSError("cannot rename")
                rename(a, b)
            for n, (place, name, fake) in enumerate(((wlan_patch, "open", full_disk), (os, "rename", fails_second))):
                out = os.path.join(top, f"broken{n}")
                setattr(place, name, fake)
                try:
                    wlan_patch.write_files(out, files)
                    raise AssertionError("no error")
                except OSError:
                    pass
                finally:
                    if place is os:
                        os.rename = rename
                    else:
                        del wlan_patch.open
                assert os.listdir(out) == [], "something half done stayed"

            out = os.path.join(top, "damaged")
            for elf, at in ((self.driver_elf, 1), (self.chip_elf, 2)):
                data = Path(elf).read_bytes()
                for cut in (8, 30, 100, len(data) // 2, len(data) - 1):
                    bad = os.path.join(top, "cut.elf")
                    Path(bad).write_bytes(data[:cut])
                    args = [self.main_path, self.driver_elf, out, self.chip_elf]
                    args[at * 2 - 1] = bad
                    text = self.tool(*args)
                    assert text and text.startswith("Not patched: ") and "\n" not in text, (elf, cut, text)
                    assert not os.path.exists(out)
            assert self.tool(self.main_path, self.driver_elf, out, self.chip_elf) is None
            assert Path(out, "main").read_bytes() == self.patched
            assert sorted(os.listdir(out)) == ["main", "subsdk0"]

    # ---- parser and scan list
    def parse(self, w, address, ie, length=None):
        w.w(w.out, b"\xAA" * 0x40)
        result = signed(w.call(address, w.at_edge(ie), len(ie) if length is None else length, w.out))
        return result, w.r(w.out, 0x40)

    def parser(self):
        w, s, off = self.new(), self.stock(), self.new(**NOT_READY)
        for x in (w, s, off):
            x.out = x.alloc(0x40)
        rng, changed = random.Random(1), 0
        fixed = [WPA2, MIXED, WPA3, WPA3_FT, rsn([8], None), rsn([8], 0xC0, rest=b""), rsn([6, 8]), rsn([1]), rsn([18]),
                 rsn([8], group=2), rsn([8], ciphers=(9,)), rsn([8], ciphers=(4, 9)), rsn([8], version=2),
                 rsn([8, 24]), rsn([8], rest=b"\1\0" + bytes(16) + b"\x00\x0f\xac\x06"),
                 rsn([8], rest=b"\1\0" + bytes(3)),
                 rsn([8], rest=b"\0\0" + b"\x00\x0f\xac\x0c"), b"", b"\x30", b"\x30\x00", b"\x30\x02\x01\x00",
                 bytes.fromhex("dd16506f9a120100000fac040100000fac040100000fac08"),
                 bytes.fromhex("dd160050f20101000050f20201000050f20201000050f202")]
        for case in range(2500):
            ie = fixed[case] if case < len(fixed) else damaged(rng, rng.choice(fixed[:17]))
            length = len(ie) if case < len(fixed) or rng.randrange(4) else rng.randrange(len(ie) + 1)
            ie = ie[:length]
            result, out = self.parse(s, 0x34CA0, ie)
            want = bytearray(out)
            if result == 0 and model_wpa3_only(ie):
                key_mgmt, caps = struct.unpack_from("<Ii", out, 0x14)
                struct.pack_into("<IiI", want, 0x14, key_mgmt | 2, caps & ~0xC0, struct.unpack_from("<I", out, 0x1C)[0])
                struct.pack_into("<I", want, 0x30, 0x20)
                changed += 1
            assert self.parse(w, 0x34CA0, ie) == (result, bytes(want)), ie.hex()
            if case % 5 == 0:
                assert self.parse(off, 0x34CA0, ie) == (result, out), "changed although not ready"
        assert changed > 100, changed
        assert struct.unpack_from("<I", self.parse(w, 0x34CA0, WPA3)[1], 0x14)[0] == 2
        assert struct.unpack_from("<I", self.parse(s, 0x34CA0, WPA3)[1], 0x14)[0] == 0

    def parser_other_callers(self):
        """Two places that call the parser directly: the protection check, and a part of the network choice."""
        for x, expected in ((self.new(), 0), (self.stock(), 1), (self.new(**NOT_READY), 1)):
            sm = x.alloc(0x800)
            x.w32(sm + 0x530, 1)
            for ie, protected in ((WPA3, expected), (MIXED, 1), (WPA2, 0)):
                x.w64(sm + 0x568, x.put(ie))
                x.w64(sm + 0x580, len(ie))
                assert x.call(0x2A730, sm) == protected, "management protection"
                bss = x.bss(RATES + ie, SSID)
                x.run(0x3E784, 0x3E7F4, x21=bss, x27=0)  # reaches this place only if the parser accepts the element
                key_mgmt = x.r32(STACK + 0x10000 - 0x800 + x.v.choice_rsn + 0x14)
                assert key_mgmt == (2 if ie != WPA3 or not expected else 0), "network choice"
                out = x.alloc(512)
                n = x.call(0x2A5E0, sm, out, 512) & 0xFFFFFFFF
                text = x.r(out, n)
                assert b"pairwise_cipher=" in text
                assert (b"pmf=" in text) == (ie == MIXED or ie == WPA3 and bool(expected)), ("status text", text)

    def parser_hosted(self):
        """The two places that check a client while we host must judge it as the original does."""
        _, ours, _ = wlan_patch.read_nso(self.patched)
        _, plain, _ = wlan_patch.read_nso(self.original)
        for site in map(self.at, HOSTED_CALLS):
            assert ours[0][1][site:site + 4] == plain[0][1][site:site + 4]
        w, s = self.new(), self.stock()
        for ie, want in ((WPA2, 0), (MIXED, 0), (WPA3, 4), (WPA3_FT, 4)):
            assert [x.call(0x96030, x.put(ie), len(ie)) for x in (s, w)] == [want, want], ("element check", ie.hex())
            results = []
            for x in (s, w):
                # a network that hosts with WPA2: protocols, group and pairwise AES, method "password"
                ap, client = x.alloc(0x200), x.alloc(0x400)
                for at, value in ((0x48, 2), (0x50, 2), (0x58, 0x10), (0x7C, 0x10)):
                    x.w32(ap + at, value)
                result = x.call(0x96110, ap, client, 2437, x.at_edge(ie), len(ie), 0, 0, 0) & 0xFFFFFFFF
                state = bytearray(x.r(client, 0x400))
                copy = x.r64(client + 0x2B8)  # its own copy of the element, at another heap address in each module
                state[0x2B8:0x2C0] = x.r(copy, len(ie)) if copy else bytes(8)
                results.append((result, x.r(ap, 0x200), bytes(state)))
            assert results[0] == results[1] and results[1][0] == want, ("client check", ie.hex(), results[1][0])

    def whole_connection(self):
        """wlan's real network choice, security choice, join, association and success, with one set of objects."""
        for x, works in ((self.new(), True), (self.stock(), False)):
            for ie, h2e in ((WPA3, False), (WPA3 + H2E, True), (WPA2, None), (MIXED, None)):
                x.w32(x.wpa_s + 0x318, 0)
                bss, net = x.bss(b"\0" + bytes([len(SSID)]) + SSID + RATES + ie, SSID), x.network(SSID, PASSWORD)
                x.w(net + 0x28, x.r(bss + 0x30, 6))  # nifm asks for one router by address
                x.w32(net + 0x50, 1)
                conf = x.r64(x.wpa_s + 0x118)
                x.w64(conf, net)
                chosen = x.call(0x3E5C0, x.wpa_s, 0, bss, net, 0, 1)
                if ie[:len(WPA3)] == WPA3 and not works:
                    assert chosen == 0, "the original should not choose this network"
                    continue
                assert chosen == net, "not chosen"
                out, size = x.alloc(500), x.put(struct.pack("<Q", 500))
                assert signed(x.call(0x1EBF0, x.wpa_s, bss, net, out, size)) == 0
                own = x.r(out, x.r64(size))
                assert x.r32(x.wpa_s + 0x18C) == 2
                assert own.hex() == "30140100000fac040100000fac040100000fac020000", own.hex()
                result, sent = x.associate(bss, net, own)
                assert result == 0
                assert any(n[1] == "switch_sec_cfg" and n[3][8] == 1 for n in sent) == (h2e is not None)
                if h2e is not None:
                    self.check_message([n for n in sent if n[1] == "switch_sec_cfg"][1][3], 1, PASSWORD, SSID, h2e)
                    assert x.event(1) and x.r32(x.wpa_s + 0x318) == 6
                    assert self.success(x)(x.event(46, data=SECURED)) and self.in_use(x) == 1
                    assert [n[2] for n in x.event(16)] == [0xB] and self.in_use(x) == 0, "connection lost"

    def scan(self):
        w, s, off = self.new(), self.stock(), self.new(**NOT_READY)
        rng, changed = random.Random(2), 0

        def copy(x, data, shift):
            entry = x.alloc(0x54 + len(data) + 32, b"\x77") + shift
            source = x.at_edge(bytes(0xB8) + data)
            x.run(0x17AE4, 0x17AF4, x23=entry, **{x.v.copy_source: source, x.v.copy_length: len(data)})
            assert x.r(source + 0xB8, len(data)) == data, "the source was changed"
            assert set(x.r(entry, 0x54) + x.r(entry + 0x54 + len(data), 16)) == {0x77}, "wrote outside"
            return x.r(entry + 0x54, len(data))
        kinds = [WPA2, MIXED, WPA3, WPA3_FT, H2E, RATES, VENDOR, rsn([8], None), b"\x00\x04test"]
        for case in range(1500):
            parts = [rng.choice(kinds) for _ in range(rng.randrange(8))]
            if case % 2:
                parts = [damaged(rng, p) if rng.randrange(3) == 0 else p for p in parts]
            data = b"".join(parts)
            data = data[:rng.randrange(len(data) + 1)] if rng.randrange(4) == 0 else data
            want = model_scan(data)
            changed += want != data
            got = copy(w, data, rng.randrange(8))
            assert got == want, data.hex()
            if case % 5 == 0:
                assert copy(s, data, 1) == data == copy(off, data, 1)
        assert changed > 300
        got = copy(w, RATES + WPA3 + H2E + WPA3, 0)
        assert got == RATES + rsn([2], 0) + H2E + rsn([2], 0)

    # ---- connecting
    WPA3_STEPS = ["wpaie", "switch_sec_cfg", "switch_sec_cfg", "wsec", "wpa_auth", "auth", "mfp"]

    def extra(self, w, s, *args, **kw):
        """Joins with both modules. Returns (both results, the requests that only the patched one made)."""
        (r1, ours), (r2, plain) = self.join(w, *args, **kw), self.join(s, *args, **kw)
        at = next((i for i, (a, b) in enumerate(zip(ours, plain)) if a != b), len(plain))
        n = len(ours) - len(plain)
        if n >= 0 and ours[:at] + ours[at + n:] == plain:
            return r1, r2, ours[at:at + n]
        return r1, r2, None

    def stock_joins(self):
        """Without WPA3-only networks: the same requests to the chip in the same order, ready or not."""
        wep = b"\x01\x02\x03\x04\x05"
        for ifidx in (0, 1):
            for w in (self.new(ifidx=ifidx), self.new(ready=False, ifidx=ifidx)):
                s = self.stock(ifidx)
                for elements in (WPA2, MIXED, b"", VENDOR, rsn([8], group=2), WPA2 + H2E):
                    for own in (OWN_IE, b""):
                        assert self.extra(w, s, elements, own=own) == (0, 0, []), elements.hex()
                assert self.extra(w, s, WPA2, password=None) == (0, 0, [])
                assert self.extra(w, s, WPA2, password=wep) == (0, 0, [])
                for name in ("wpaie", "wpa_auth", "auth", "wsec", "join"):
                    w.fail = s.fail = {name: -5}
                    assert self.extra(w, s, WPA2) == (-5, -5, []), name
                assert self.in_use(w) == 0
        w, s = self.new(**NOT_READY), self.stock()
        assert self.extra(w, s, WPA3) == (0, 0, []), "must do nothing before the chip code is loaded"

    def wep_after_wpa3(self):
        """The first WEP join after WPA3: the chip is cleared before it gets the key, because clearing deletes keys."""
        for ifidx in (0, 1):
            w, s = self.new(ifidx=ifidx), self.stock(ifidx)
            (r1, ours), (r2, plain) = (self.join(x, b"", wep_key=WEP_KEY) for x in (w, s))
            assert (r1, r2) == (0, 0) and ours == plain and "wsec_key" in [n[1] for n in ours]
            self.wpa3_join(w)
            r1, r2, extra = self.extra(w, s, b"", wep_key=WEP_KEY)
            assert (r1, r2) == (0, 0) and extra is not None and len(extra) == 2
            self.check_message(extra[0][3], 0)
            assert extra[1] == ("int", "mfp", ifidx, 0)
            names = [n[1] for n in w.iovars]
            assert names.index("switch_sec_cfg") < names.index("mfp") < names.index("wsec_key") < names.index("join")
            assert self.extra(w, s, b"", wep_key=WEP_KEY) == (0, 0, [])

    def open_mode(self, w):
        """The driver operation that opens a mode. Returns (result, requests to the chip)."""
        for address in (0x69920, 0xFA7E0):
            w.stub(address, lambda: 0)
        w.stub(0x6F650, lambda: -1)
        w.stub(0x6D4B0, lambda: 1)
        w.iovars.clear()
        result = w.call(0x62DC0, w.drv, 3, 3, 0) & 0xFFFFFFFF
        return result, list(w.iovars)

    def mode_change(self):
        """Opening a mode after WPA3 also turns "mfp" off, which the original never sets and so never resets."""
        def extra(w, s):
            (r1, ours), (r2, plain) = self.open_mode(w), self.open_mode(s)
            assert r1 == r2
            at = next((i for i, (a, b) in enumerate(zip(ours, plain)) if a != b), len(plain))
            n = len(ours) - len(plain)
            assert n >= 0 and ours[:at] + ours[at + n:] == plain, "the original requests changed"
            assert not n or at >= 1 and ours[at - 1][1] != "switch_sec_cfg"
            return ours[at:at + n], plain
        for ifidx in (0, 1):
            w, s = self.new(ifidx=ifidx), self.stock(ifidx)
            got, plain = extra(w, s)
            assert got == [] and any(n[:2] == ("ioctl", 3) for n in plain), "no WPA3 yet: the same as the original"
            self.wpa3_join(w)
            got, _ = extra(w, s)
            assert len(got) == 2
            self.check_message(got[0][3], 0)
            assert got[0][:3] == ("set", "switch_sec_cfg", ifidx) and got[1] == ("int", "mfp", ifidx, 0)
            assert w.settings["mfp"] == 0 and self.in_use(w) == 0
            sent = [n[:2] for n in w.iovars]
            assert sent.index(("ioctl", 3)) < sent.index(("set", "switch_sec_cfg")), "after the original"
            assert extra(w, s)[0] == [], "clearing once is enough"
            assert self.extra(w, s, WPA2) == (0, 0, [])
            self.wpa3_join(w)  # a failed clear must be tried again
            w.fail = {"switch_sec_cfg": -5}
            w.iovars.clear()
            assert len(self.open_mode(w)[1]) == len(plain) + 2
            w.fail = {}
            assert len(self.extra(w, s, WPA2)[2]) == 2 and self.extra(w, s, WPA2) == (0, 0, [])
            self.wpa3_join(w)  # and so must "mfp", which the chip may refuse while the mode changes
            w.fail = {"mfp": -5}
            assert len(self.open_mode(w)[1]) == len(plain) + 2
            w.fail = {}
            assert len(self.extra(w, s, WPA2)[2]) == 2 and w.settings["mfp"] == 0
            assert self.extra(w, s, WPA2) == (0, 0, [])
        w, s = self.new(**NOT_READY), self.stock()
        assert extra(w, s)[0] == []

    def check_message(self, data, op, password=b"", ssid=SSID, h2e=False):
        assert len(data) == 192
        f = struct.unpack("<IHH8B8x32s64s64s8s", data)
        assert f[:4] == (0x43455353, 1, 192, op) and data[15:24] == bytes(9)
        if op != 1:
            assert not any(data[9:])
            return
        ie = bytes.fromhex("301a0100000fac040100000fac040100000fac08c0000000000fac06")
        assert f[4:10] == (8, 6 | 8 * h2e, len(ssid), len(password), len(ie), 3 * h2e)
        assert (f[11], f[12], f[13]) == (ssid.ljust(32, b"\0"), password.ljust(64, b"\0"), ie.ljust(64, b"\0"))
        assert f[14] == (H2E if h2e else b"").ljust(8, b"\0")

    def our_memory(self, w):
        return w.r(BASE + MAIN_SIZE, w.regions[-1][0] + w.regions[-1][1] - BASE - MAIN_SIZE)

    def no_secret_left(self, w, password):
        assert password not in w.stack, "the password is still on the stack"
        assert password not in self.our_memory(w), "the password is still in our module's memory"

    def wpa3_join(self, w, elements=WPA3, h2e=False, password=PASSWORD, ssid=SSID):
        w.fail = {}
        result, sent = self.join(w, elements, password, ssid)
        assert result == 0
        at = next(i for i, x in enumerate(sent) if x[1] == "switch_sec_cfg") - 1
        i = w.ifidx
        assert sent[at] == ("set", "wpaie", i, b"")
        assert sent[at + 1][:3] == sent[at + 2][:3] == ("set", "switch_sec_cfg", i)
        self.check_message(sent[at + 1][3], 2)
        self.check_message(sent[at + 2][3], 1, password, ssid, h2e)
        want = [("int", "wsec", i, 4), ("int", "wpa_auth", i, 0x80), ("int", "auth", i, 0), ("int", "mfp", i, 2)]
        assert sent[at + 3:-1] == want and sent[-1][1] == "join", "the join must come last"
        self.no_secret_left(w, password)
        assert self.in_use(w) == 1
        return sent

    def joins(self):
        for ifidx in (0, 1):
            w = self.new(ifidx=ifidx)
            self.wpa3_join(w)
            self.wpa3_join(w, WPA3 + H2E, h2e=True)
            self.wpa3_join(w, H2E + WPA3, h2e=True)
            self.wpa3_join(w, WPA3 + HNP_ONLY)
            self.wpa3_join(w, WPA3 + b"\xf4\x00")
            self.wpa3_join(w, WPA3_FT, password=b"8 chars.", ssid=b"\0\xff" * 16)
            self.wpa3_join(w, password=b"x" * 63, ssid=b"s")

    def bad_passwords(self):
        w = self.new()
        for password in (None, b"", b"7 chars", b"x" * 64, b"x" * 200):
            result, sent = self.join(w, WPA3, password)
            assert result == -22 and sent == [], "the join must be refused without contacting the chip"
            assert self.in_use(w) == 0
        self.wpa3_join(w)

    def changes_of_network(self):
        """WPA3, then WPA2, then WPA3, and what the chip is told in between."""
        w, s = self.new(), self.stock()
        for _ in range(2):
            self.wpa3_join(w)
            r1, r2, extra = self.extra(w, s, WPA2)
            assert (r1, r2) == (0, 0) and extra is not None and len(extra) == 2
            self.check_message(extra[0][3], 0)
            assert extra[1] == ("int", "mfp", 0, 0) and self.in_use(w) == 0
            assert self.extra(w, s, WPA2) == (0, 0, []), "clearing once is enough"
        self.wpa3_join(w)
        w.fail = {"switch_sec_cfg": -5, "mfp": -5}
        r1, _, extra = self.extra(w, s, WPA2)
        assert r1 == 0 and len(extra) == 2, "a failed clear must not stop a WPA2 join"
        w.fail = {}
        assert len(self.extra(w, s, WPA2)[2]) == 2, "a failed clear must be tried again"
        assert self.extra(w, s, WPA2) == (0, 0, [])

    def failures(self):
        """Each request to the chip fails once. The join must stop, and the chip must be cleared."""
        for ifidx in (0, 1):
            w = self.new(ifidx=ifidx)
            for step, name in enumerate(self.WPA3_STEPS):
                seen = [0]

                def fail(note, step=step):
                    # the names also occur in the stock part of the join: count from the first empty wpaie
                    seen[0] += 1
                    return -5 if seen[0] == nth else 0
                nth = {0: 2, 1: 1, 2: 2, 3: 2, 4: 3, 5: 2}.get(step, 1)
                w.fail = {name: fail}
                result, sent = self.join(w, WPA3)
                assert result == -5, f"{name} (step {step}): {result}"
                assert not any(x[1] == "join" for x in sent), f"{name}: the join was still sent"
                if step:
                    self.check_message(sent[-2][3], 0)
                    assert sent[-1] == ("int", "mfp", ifidx, 0)
                assert self.in_use(w) == 0
                self.no_secret_left(w, PASSWORD)
                self.wpa3_join(w)
            w.fail = {"join": -5}
            result, sent = self.join(w, WPA3)
            assert result == -5 and sent[-1] == ("int", "mfp", ifidx, 0) and self.in_use(w) == 0
            w.fail = {"join": lambda note, n=[0]: n.__setitem__(0, n[0] + 1) or (-114 if n[0] == 1 else 0)}
            result, sent = self.join(w, WPA3)
            assert result == 0 and [x[1] for x in sent].count("join") == 2, "the second try goes through our hook too"
            assert [x[3][8] for x in sent if x[1] == "switch_sec_cfg"] == [2, 1, 0, 2, 1] and self.in_use(w) == 1

    def unknown_to_chip(self):
        w, s = self.new(), self.stock()
        w.out = s.out = w.alloc(0x40)
        s.alloc(0x40)
        w.fail = {"switch_sec_cfg": -23}
        result, sent = self.join(w, WPA3)
        assert result == -23 and not any(x[1] == "join" for x in sent)
        w.fail = {}
        assert self.parse(w, 0x34CA0, WPA3) == self.parse(s, 0x34CA0, WPA3), "WPA3 must be off from now on"
        assert self.extra(w, s, WPA3) == (0, 0, []) and self.extra(w, s, WPA2) == (0, 0, [])

        w, s = self.new(), self.stock()  # the setting exists, but "mfp" does not
        w.out = s.out = w.alloc(0x40)
        s.alloc(0x40)
        w.fail = {"mfp": -23}
        result, sent = self.join(w, WPA3)
        assert result == -23 and not any(x[1] == "join" for x in sent) and self.in_use(w) == 0
        self.check_message(sent[-2][3], 0)
        assert self.parse(w, 0x34CA0, WPA3) == self.parse(s, 0x34CA0, WPA3), "WPA3 must be off from now on"
        w.fail = {}
        assert self.extra(w, s, WPA3) == (0, 0, []) and self.extra(w, s, WPA2) == (0, 0, [])

    def wrong_connection(self):
        """Missing or unexpected objects must lead to Nintendo's normal path."""
        w = self.new()
        bss, net = w.bss(RATES + WPA3, SSID), w.network(SSID, PASSWORD)
        associate = w.associate
        for breakage in ("work", "connection", "bss", "network", "other bss", "bssid", "no bssid", "ssid", "ssid length",
                         "copy of bssid"):
            def call(address, *args):
                if address != 0x62850:
                    return Wlan.call(w, address, *args)
                work = w.r64(w.wpa_s + 0x750)
                connection = w.r64(work + 0x30)
                place, value = {"work": (w.wpa_s + 0x750, 0), "connection": (work + 0x30, 0),
                                "bss": (connection + 8, 0), "network": (connection + 16, 0),
                                "other bss": (connection + 8, w.bss(WPA3, SSID)), "bssid": (args[1], w.put(bytes(6))),
                                "no bssid": (args[1], 0),
                                "copy of bssid": (args[1], w.put(w.r(bss + 0x30, 6))),
                                "ssid": (args[1] + 0x10, w.put(SSID)), "ssid length": (args[1] + 0x18, 5)}[breakage]
                w.w64(place, value)
                return Wlan.call(w, address, *args)
            w.call = call
            result, sent = associate(bss, net, OWN_IE)
            del w.call
            # The last one is right: with "force_skip_scan", wlan passes the address from the saved network.
            wpa3 = breakage == "copy of bssid"
            assert result == 0 and any(x[1] == "switch_sec_cfg" for x in sent) == wpa3, breakage

    # ---- events
    def success(self, w):
        want = [("event", w.wpa_s, 0x38), ("cancel timer", w.wpa_s), ("state", w.wpa_s, 9), ("port enabled",),
                ("port valid",)]
        return lambda log: (len(log) == 5 and all(a[:len(b)] == b for a, b in zip(log, want)) and
                            log[3][2] == log[4][2] == 1)

    def events(self):
        for ifidx in (0, 1):
            w = self.new(ifidx=ifidx)
            good = self.success(w)
            assert w.event(46, data=SECURED) == [], "no WPA3 connection yet"
            self.wpa3_join(w)
            w.w32(w.wpa_s + 0x318, 6)
            for bad in (dict(data=SECURED[:23]), dict(data=b""), dict(data=b"XXXX" + SECURED[4:]),
                        dict(data=SECURED[:4] + b"\2" + SECURED[5:]), dict(data=SECURED, ifidx=5),
                        dict(data=SECURED, ifidx=9), dict(data=SECURED, address=bytes(6))):
                assert w.event(46, **bad) == [] and self.in_use(w) == 1, bad
            assert good(w.event(46, data=SECURED)) and w.r32(w.wpa_s + 0x318) == 9
            assert w.event(46, data=SECURED) == [], "only once per connection"
            w.w32(w.wpa_s + 0x318, 6)
            assert w.event(46, data=SECURED) == []

            self.wpa3_join(w)  # the answer comes before wlan reached the right state
            assert w.event(46, data=SECURED) == [] and w.event(4) == []
            w.w32(w.wpa_s + 0x318, 6)
            assert good(w.event(4)) and w.event(4) == []

            self.wpa3_join(w)  # remembered, then the connection ends or a new one starts: must not be used
            assert w.event(46, data=SECURED) == []
            w.w32(w.wpa_s + 0x318, 0)
            assert w.event(4) == [] and self.in_use(w) == 0
            w.w32(w.wpa_s + 0x318, 6)
            assert w.event(4) == []
            self.wpa3_join(w)
            assert w.event(46, data=SECURED) == []
            self.wpa3_join(w)
            w.w32(w.wpa_s + 0x318, 6)
            assert w.event(4) == [], "a remembered success was used for the next connection"
            assert good(w.event(46, data=SECURED))

            report = [("report", w.wpa_s, 3, 5, 0, 0)]
            for reason, state, want in ((14, 5, report), (15, 5, []), (16, 5, []), (15, 6, []),
                                        (14, 6, [("deauthenticate", w.wpa_s, 15)])):
                self.wpa3_join(w)
                w.w32(w.wpa_s + 0x318, state)
                w.sec_status = sec_status(keyed=0)  # the chip reports a failure only while it has no keys
                assert w.event(46, 1, reason, SECURED) == want and self.in_use(w) == 0, (reason, state)
                assert not [x for x in w.event(4) if x[2] == 0x38]
                w.sec_status = sec_status()
            w.sec_status = sec_status(keyed=0)
            self.wpa3_join(w)
            w.w64(w.wpa_s + 0x2B0, 0)
            assert w.event(46, 1, 14, SECURED) == []
            w.w64(w.wpa_s + 0x2B0, w.report)
            # the normal events for a refused login: wlan's own handling must follow
            self.wpa3_join(w)
            assert w.event(46, 1, 14, SECURED) == report
            assert [x[2] for x in w.event(0, 1)] == [0xB] and w.r32(w.wpa_s + 0x318) == 0
            w.sec_status = sec_status()

            self.wpa3_join(w)  # the interface is gone: its memory must not be used
            w.w64(w.drv + 0x48, w.other_wpa_s)
            w.w32(w.wpa_s + 0x318, 6)
            assert w.event(46, data=SECURED) == [] and self.in_use(w) == 0
            w.w64(w.drv + 0x48, w.wpa_s)

            self.wpa3_join(w)
            self.join(w, WPA2)
            w.w32(w.wpa_s + 0x318, 6)
            assert w.event(46, data=SECURED) == [], "late event after a change to WPA2"

    def late_events(self):
        """Event 46 has no attempt number: one left over from an earlier attempt must not count for this one."""
        for ifidx in (0, 1):
            w = self.new(ifidx=ifidx)
            good = self.success(w)
            for state in (0, 3, 4):  # not yet joining: neither answer counts, and the chip is not asked
                for status, reason in ((0, 0), (1, 14), (1, 15)):
                    self.wpa3_join(w)
                    w.w32(w.wpa_s + 0x318, state)
                    w.iovars.clear()
                    assert w.event(46, status, reason, SECURED) == [] and w.iovars == [], (state, status, reason)
                    assert w.r32(w.wpa_s + 0x318) == state and self.in_use(w) == 0

            # the chip does not confirm a success: not keyed, unreadable, or an answer we don't know
            for answer, fail in ((sec_status(keyed=0), 0), (sec_status(keyed=2), 0), (sec_status(magic=1), 0),
                                 (sec_status(version=2), 0), (b"", 0), (sec_status(), -5)):
                for state in (5, 6):
                    self.wpa3_join(w)
                    w.w32(w.wpa_s + 0x318, state)
                    w.sec_status, w.fail = answer, {"get switch_sec_cfg": fail}
                    w.iovars.clear()
                    assert w.event(46, data=SECURED) == [] and w.r32(w.wpa_s + 0x318) == state, (answer, fail)
                    assert w.iovars == [("get", "switch_sec_cfg", ifidx, 32)]
                    w.w32(w.wpa_s + 0x318, 6)
                    assert w.event(4) == [] and self.in_use(w) == 1, "an unconfirmed success was remembered"
                    w.sec_status, w.fail = sec_status(), {}
                    assert good(w.event(46, data=SECURED)), "the confirmed one that follows"

            for reason in (14, 15, 16):  # a failure while the chip has keys is left over: this connection goes on
                self.wpa3_join(w)
                w.w32(w.wpa_s + 0x318, 6)
                assert w.event(46, 1, reason, SECURED) == [] and self.in_use(w) == 1, reason
                assert good(w.event(46, data=SECURED)), "the success that follows"
                assert w.event(46, 1, reason, SECURED) == [] and w.r32(w.wpa_s + 0x318) == 9

    def passed_on(self):
        """Events reach Nintendo's handler with the same arguments as in the original, event 69 (scan results) too."""
        w, s = self.new(), self.stock()
        self.wpa3_join(w)
        calls = {w: [], s: []}

        def record(x):
            def handler(a, b, c):
                calls[x].append((a - x.interfaces, b, c, x.r(b, 60)))
            x.stub(0x61040, handler)
        record(w), record(s)
        for kind in (0, 3, 16, 44, 46, 54, 55, 69, 72, 75, 148):
            for x in (w, s):
                x.w32(x.wpa_s + 0x318, 5)
                x.event(kind, 8 if kind == 69 else 0, 0, bytes(40))  # 46: not one of ours, it has no magic number
            assert len(calls[w]) == len(calls[s]) and calls[w][-1] == calls[s][-1], kind
        assert len(calls[w]) == 11

    def other_events(self):
        """Every other event must reach Nintendo's code unchanged, also during a WPA3 connection."""
        w, s = self.new(), self.stock()
        self.wpa3_join(w)
        self.join(s, WPA2)
        w.log.clear()
        for kind in [k for k in range(0, 150) if k not in (44, 54, 55, 69, 72, 75, 148)] + [0xFFFFFFFF]:
            for status in (0, 1, 3):
                for ifidx in (0, 5, 7):
                    a, b = (x.event(kind, status, 2, bytes(4 if kind == 60 else 40), ifidx, flags=1) for x in (w, s))
                    for x in (w, s):
                        x.w32(x.wpa_s + 0x318, 5)
                    relative = lambda x, log: [(e[0], e[1] - x.wpa_s) + e[2:3 if e[2] == 0x10 else 4] for e in log]
                    assert relative(w, a) == relative(s, b), f"event {kind} status {status}"

    def key_messages(self):
        """Key messages from the network must not reach the supplicant during a WPA3 connection, and only then."""
        frame, sender = bytes([2, 3, 0, 0x5F, 2, 0, 0x8A]) + bytes(92), bytes.fromhex("06aabbccddee")
        w, s = self.new(), self.stock()

        def receive(x, wpa_s, state, ap=0):
            x.w32(wpa_s + 0x318, state)
            x.w32(wpa_s + 0x338, 0)
            x.w32(wpa_s + 0x18C, 2)
            x.w(wpa_s + 0x138, sender)
            x.w64(wpa_s + 0x588, ap)
            x.log.clear()
            before = x.r(wpa_s, 0xC00)
            x.call(0x22EB0, wpa_s, x.put(sender), x.put(frame), len(frame))
            after = x.r(wpa_s, 0xC00)
            x.w64(wpa_s + 0x588, 0)
            x.w64(wpa_s + 0x530, 0)
            return list(x.log), [i for i in range(0, 0xC00, 8) if before[i:i + 8] != after[i:i + 8]]
        hosted = lambda x: x.stub(0x9C380, lambda wpa_s: x.log.append(("hosting", wpa_s - x.wpa_s)))
        hosted(w), hosted(s)
        for state in (0, 5, 6, 9):
            for name in ("wpa_s", "other_wpa_s"):
                assert receive(w, getattr(w, name), state) == receive(s, getattr(s, name), state)
        assert ("key message", frame) in receive(w, w.wpa_s, 9)[0]
        self.wpa3_join(w)
        for state in (5, 6):
            assert receive(w, w.wpa_s, state) == ([], []), "before success"
        w.event(46, data=SECURED)
        for state in (6, 9):
            assert receive(w, w.wpa_s, state) == ([], []), "after success"
        assert receive(w, w.other_wpa_s, 9) == receive(s, s.other_wpa_s, 9), "another interface"
        assert receive(w, w.wpa_s, 9, ap=1) == receive(s, s.wpa_s, 9, ap=1) and s.log[0][0] == "hosting"
        assert receive(w, w.wpa_s, 0) == receive(s, s.wpa_s, 0), "not connected"
        w.w32(w.wpa_s + 0x318, 0)
        w.event(4)
        assert receive(w, w.wpa_s, 9) == receive(s, s.wpa_s, 9), "after the connection"

    def sleep_mode(self):
        """The setting is passed on unless a WPA3 connection is in use."""
        w, s = self.new(), self.stock()

        def ask(x, setting):
            x.w(BASE + x.at(0x2422C8) + 5, bytes([setting]))
            return x.run(0xE4618, 0xE4624) & 1
        assert w.r64(BASE + w.at(0x1704C8)) == BASE + w.at(0x2422C8)
        for setting in (0, 1):
            assert ask(w, setting) == ask(s, setting) == setting
        self.wpa3_join(w)
        assert ask(w, 1) == ask(w, 0) == 0
        w.w32(w.wpa_s + 0x318, 6)
        w.event(46, data=SECURED)
        assert ask(w, 1) == 0
        self.join(w, WPA2)
        assert ask(w, 1) == 1

    # ---- everything together with the chip code
    def with_chip(self):
        """The message our module builds is given to the real chip code, which then connects to the simulated router."""
        path = str(Path(__file__).parents[2] / "chip" / "test")
        sys.path.insert(0, path)
        import importlib.util
        spec = importlib.util.spec_from_file_location("chip_emulate", path + "/emulate.py")
        chip_test = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(chip_test)
        for h2e in (False, True):
            for password in (PASSWORD, b"not the password"):
                w = self.new()
                sent = self.wpa3_join(w, WPA3 + (H2E if h2e else b""), h2e, password, chip_test.SSID)
                chip = chip_test.Chip(self.firmware, self.chip_elf)
                chip.start()
                for x in sent:
                    if x[1] == "switch_sec_cfg":
                        assert chip.iovar(1, x[3])[0] == 0, "the chip refused our message"
                keyed = lambda: chip.status()[9]
                assert keyed() == 0
                ap = chip_test.sae(chip, PASSWORD, h2e)
                if password == PASSWORD:
                    element = chip_test.router
                    fw = element.FourWay(8, ap.pmk, chip_test.AP, chip_test.OWN)
                    assert chip.eapol(fw.m1()) == 1
                    fw.on_m2(chip.sent.pop()[1])
                    assert chip.eapol(fw.m3()) == 1 and fw.on_ack(chip.sent.pop()[1])
                kind, status, reason = chip.events[-1]
                assert keyed() == (password == PASSWORD)
                w.sec_status = chip.iovar(0, bytes(32))[1]  # what the module reads is the real chip code's answer
                w.w32(w.wpa_s + 0x318, 6 if password == PASSWORD else 5)
                log = w.event(kind, status, reason, SECURED)
                assert self.success(w)(log) if password == PASSWORD else (reason, len(log)) == (14, 1), (reason, log)
                for x in sent:  # a new password clears "keyed", so an older success can't be confirmed
                    if x[1] == "switch_sec_cfg":
                        assert chip.iovar(1, x[3])[0] == 0
                assert keyed() == 0

        # The WEP key after WPA3, against the chip code's own key deletion (keys are at bsscfg+0x6c, length at +16)
        w = self.new()
        configure = self.wpa3_join(w, ssid=chip_test.SSID)
        chip = chip_test.Chip(self.firmware, self.chip_elf)
        chip.start()
        deleted = []
        chip.stub(chip.sym["switch_a3_key_delete"], lambda wlc, cfg, key: deleted.append(key))
        result, sent = self.join(w, b"", wep_key=WEP_KEY)
        assert result == 0 and any(x[1] == "wsec_key" for x in sent)
        for x in configure + sent:
            if x[1] == "wsec_key":
                key = chip.put(struct.pack("<5I", 0, 0, 0, 0, len(WEP_KEY)))
                chip.w32(chip.cfg + 0x6C, key)
            if x[1] == "switch_sec_cfg":
                assert chip.iovar(1, x[3])[0] == 0
        assert any(x[1] == "wsec_key" for x in sent) and deleted == [], "the chip deleted the WEP key"

    def stack(self):
        """Extra stack use compared with the original, on the same steps."""
        w, s = self.new(), self.stock()
        w.deepest = s.deepest = 0
        self.join(w, WPA3)
        self.join(s, WPA2)
        self.deepest["connect"] = (w.deepest, s.deepest)
        w.w32(w.wpa_s + 0x318, 6)
        w.deepest = s.deepest = 0
        w.event(46, data=SECURED)
        w.event(5, 0, 2)
        s.event(5, 0, 2)
        self.deepest["event"] = (w.deepest, s.deepest)
        w.deepest = s.deepest = 0
        w.out, s.out = w.alloc(64), s.alloc(64)
        self.parse(w, 0x34CA0, WPA3)
        self.parse(s, 0x34CA0, WPA3)
        self.deepest["parser"] = (w.deepest, s.deepest)
        assert all(a - b <= 400 for a, b in self.deepest.values()), self.deepest

    def reload(self):
        """The chip is started again, as after sleep: old state must be forgotten."""
        w, s = self.new(), self.stock()
        self.wpa3_join(w)
        w.run_loader(w.bus)
        assert self.in_use(w) == 0 and self.extra(w, s, WPA2) == (0, 0, [])
        self.wpa3_join(w)

    # ---- channels 149-165
    def new_on(self):
        w = Wlan(*self.on)
        w.objects()
        w.memory = w.download()
        return w

    def channels_off(self):
        """Without the option nothing about channels is in main, and hosting goes where the original takes it."""
        _, ours, _ = wlan_patch.read_nso(self.patched)
        _, plain, _ = wlan_patch.read_nso(self.original)
        text = [i for i, (a, b) in enumerate(zip(ours[0][1], plain[0][1])) if a != b]
        hooks = wlan_patch.HOOKS + (wlan_patch.DIAGNOSTIC_HOOKS if "hook_link_report" in self.symbols else [])
        assert set(text) <= {site + i for site, *_ in hooks for i in range(4)}
        assert ours[1][1] == plain[1][1]
        code, symbols = chip_patch.load_elf(self.chip_elf)
        want = chip_patch.patch(self.firmware, code, symbols)[:FIRMWARE_SIZE]
        at = wlan_patch.FIRMWARE - plain[2][0]
        assert ours[2][1] == plain[2][1][:at] + want + plain[2][1][at + FIRMWARE_SIZE:]
        said = []
        assert wlan_patch.run(self.main_path, self.driver_elf, self.chip_elf, say=said.append)["main"] == self.patched
        assert not any("149-165" in line or "hook_host" in line for line in said)
        assert self.host(self.new(), 5000, 149, 0) == self.host(self.stock(), 5000, 149, 0)
        assert self.host(self.new(), 5000, 149, 0)[1][0][0] == 5745

    def channels_patch(self):
        """With the option: nine more firmware bytes and one more hook, both listed, and nothing else."""
        _, off, _ = wlan_patch.read_nso(self.patched)
        _, on, _ = wlan_patch.read_nso(self.on[0])
        diff = [at + i for (at, a), (_, b) in zip(off, on) for i in range(len(a)) if a[i] != b[i]]
        assert diff == [HOST_SITE + i for i in range(4)] + CHANNEL_BYTES, [hex(v) for v in diff]
        assert on[0][1][HOST_SITE:HOST_SITE + 4] == wlan_patch.branch(HOST_SITE, self.symbols["hook_host_frequency"],
                                                                      True)
        said = []
        files = wlan_patch.run(self.main_path, self.driver_elf, self.chip_elf, say=said.append, channels_149=True)
        assert (files["main"], files["subsdk0"]) == self.on
        assert any("--channels-149 is ON" in line for line in said)
        listed = [line for line in said if "channels 149-165," in line or "hook_host_frequency" in line]
        assert len(listed) == 8, listed  # seven runs of bytes and the hook

        driver, symbols = wlan_patch.load_driver(self.driver_elf)
        header, segments, zeroed = wlan_patch.read_nso(self.original)
        new, changes = wlan_patch.patch_main(segments, driver, symbols, self.chip_elf, True)
        wlan_patch.check_changes(segments, new, changes)
        for i in [i for i, c in enumerate(changes) if "149-165" in c[3] or "host_frequency" in c[3]]:
            try:
                wlan_patch.check_changes(segments, new, changes[:i] + changes[i + 1:])
                raise AssertionError(f"unlisted change not found: {changes[i]}")
            except wlan_patch.Refused:
                pass
        for address, original, *_ in channel_patch.CHANGES:
            for i in range(len(original) // 2):
                changed = bytearray(self.firmware)
                changed[address - channel_patch.BASE + i] ^= 0x80
                try:
                    channel_patch.patch(bytes(changed))
                    raise AssertionError(f"unexpected byte accepted at {address + i:#x}")
                except ValueError:
                    pass
        text = bytearray(segments[0][1])
        text[HOST_SITE] ^= 1
        try:
            wlan_patch.patch_main([(0, bytes(text))] + segments[1:], driver, symbols, self.chip_elf, True)
            raise AssertionError("unexpected instruction accepted")
        except wlan_patch.Refused:
            pass
        with tempfile.TemporaryDirectory() as top:
            for n, args in enumerate((["--channels-149", self.main_path, self.driver_elf],
                                      [self.main_path, self.driver_elf])):
                out = os.path.join(top, f"out{n}")
                extra = [] if n == 0 else ["--channels-149"]  # the option may stand anywhere
                assert self.tool(*args, out, self.chip_elf, *extra) is None
                assert Path(out, "main").read_bytes() == self.on[0]
            out = os.path.join(top, "typo")
            assert self.tool("--channels149", self.main_path, self.driver_elf, out) and not os.path.exists(out)

    def channels_load(self):
        """With the option, the chip gets the output of chip_patch and then channel_patch, byte for byte."""
        code, symbols = chip_patch.load_elf(self.chip_elf)
        want = channel_patch.patch(chip_patch.patch(self.firmware, code, symbols))
        memory = self.new_on().memory
        assert memory[:len(want)] == want and set(memory[len(want):]) == {0xEE}

    def host(self, w, band, channel, mode, result=0):
        """Calls the function that starts hosting. Returns (its result, [(frequency, settings)] handed on)."""
        calls = []

        def softap(context, settings):
            data = w.r(settings, 132)
            calls.append((struct.unpack_from("<I", data, 112)[0], data))
            return result
        w.stub(0xB0350, lambda: 0)  # logging
        w.stub(0x167C0, softap)
        params = w.alloc(0x84, b"<")
        w.w(params, struct.pack("<HHIB", band, channel, 2437, 1))
        w.w32(params + 12, mode)
        w.w(params + 0x5C, bytes([len(SSID)]) + SSID)
        w.next = params + 0x100  # the same addresses in every module
        return w.call(0xEFD10, 0, params) & 0xFFFFFFFF, calls

    def channels_host(self):
        """With the option, hosting from 5745 MHz on is refused. Everything else there is as in the original."""
        w, s = self.new_on(), self.stock()
        numbers = [0, 1, 6, 11, 13, 14, 36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132,
                   136, 140, 144, 148, 149, 153, 157, 161, 165, 166, 169, 177, 233, 0xFFFF]
        refused = set()
        for band in (2400, 5000, 6000, 0, 5001, 1):
            for channel in numbers:
                for mode in (10, 8, 0, 5):
                    case = band, channel, mode
                    plain, ours = self.host(s, *case), self.host(w, *case)
                    asked = mode in (10, 8, 0) and band and channel
                    if asked and frequency(band, channel) >= 5745:
                        assert plain[1][0][0] == frequency(band, channel), case
                        assert ours == (0, []), (case, ours[0])
                        refused.add((band, channel))
                    else:
                        assert ours == plain, case
                        assert not asked or plain[1][0][0] == frequency(band, channel), case
        for channel in channels.NEW20:
            assert (5000, channel) in refused
            assert self.host(s, 5000, channel, 0)[0] == 1, "the original would have started hosting"
        assert not [c for c in refused if c[0] == 2400 or c[0] == 5000 and c[1] <= 144]
        for case in ((2400, 6, 10), (5000, 36, 8), (5000, 140, 0), (5000, 149, 5)):
            assert self.host(w, *case, result=-1) == self.host(s, *case, result=-1), case

    def channels_host_caller(self):
        """What the request for a new network gets back, through the original's handler of that request."""
        results = {}
        for channel in (36, 149, 0):
            for name, w in (("stock", self.stock()), ("on", self.new_on())):
                calls = []
                w.stub(0xB0350, lambda: 0)
                w.stub(0x167C0, lambda context, settings: calls.append(1))
                for address in (0xEDF04, 0xE85DC, 0xEF89C, 0xE9AA0):
                    w.stub(address, lambda: 0)
                state, request, params = w.alloc(0x1000), w.alloc(0x100), w.alloc(0x100)
                w.w32(state + 0x318, 4)
                w.w32(state + 0x31C, 1)
                w.w64(request + 8, params)
                w.w(params, struct.pack("<HH", 5000, channel))  # security mode 0
                failed = w.call(0xE2B8C, state, request) & 0xFF
                results[channel, name] = (failed, w.r32(request + 0x40), w.r32(state + 0x318), w.r32(state + 0x31C),
                                          len(calls))
        started, refusal = (0, 0, 4, 4, 1), (1, 0xE46B, 10, 0, 0)
        assert results[36, "on"] == results[36, "stock"] == results[149, "stock"] == started, results
        # as when the original refuses a 5 GHz network without a channel
        assert results[149, "on"] == results[0, "on"] == results[0, "stock"] == refusal, results

    def channels_join_scan(self):
        """Joining and scanning on 149-165 hand on the same as in the original."""
        w, s = self.new_on(), self.stock()

        def join(x, channel, security):
            calls = []
            x.stub(0xB0350, lambda: 0)
            x.stub(0x15550, lambda context, settings: calls.append(x.r(settings, 0x88)))
            params = x.alloc(0x100)
            x.w(params, bytes([len(SSID)]) + SSID)
            x.w(params + 0x28, struct.pack("<HH", 5000, channel))
            x.w32(params + 0x30, security)
            x.next = params + 0x200
            return x.call(0xEFAF0, 0, params) & 0xFFFFFFFF, calls

        def scan(x, numbers):
            calls = []
            x.stub(0xB0350, lambda: 0)
            x.stub(0x18090, lambda: 0)
            x.stub(0x177C0, lambda context, dwell, count, list_, a, b: calls.append(x.r(list_, 4 * count)))
            params = x.alloc(0x100)
            x.w(params, b"".join(struct.pack("<HH", 5000, c) for c in numbers))
            x.w(params + 0x98, bytes([len(numbers)]))
            x.next = params + 0x200
            return x.call(0xEF950, x.alloc(8), params, 0, 0, 0) & 0xFFFFFFFF, calls
        for channel in [36, 100] + channels.NEW20:
            for security in (0, 1, 7, 8, 10):
                got = join(w, channel, security)
                assert got == join(s, channel, security), (channel, security)
                assert got[0] == 1 and struct.unpack_from("<I", got[1][0], 0x7C)[0] == 5000 + 5 * channel
        numbers = [36, 100] + channels.NEW20
        got = scan(w, numbers)
        assert got == scan(s, numbers)
        assert list(struct.unpack(f"<{len(numbers)}I", got[1][0])) == [5000 + 5 * c for c in numbers]

    def channels_profiles(self):
        """The firmware's own regulatory code, on what each build writes into the chip."""
        _, segments, _ = wlan_patch.read_nso(self.original)
        table = segments[1][1][0x137E30 - segments[1][0]:][:19 * 16]
        countries = {}
        for code, name, rev in struct.iter_unpack("<4s4si4x", table):
            countries[code.rstrip(b"\0").decode()] = (name.rstrip(b"\0").decode(), rev)
        countries = {code: countries[code] for code in ("U0", "U1", "U2", "U4")}
        assert countries["U1"] == ("JP", 928), countries
        off, on = self.new().memory, self.new_on().memory
        channels.check(off[:FIRMWARE_SIZE], on[:FIRMWARE_SIZE], countries)

    LIST = [
        ("Patch tool: refuses unknown or damaged input", "patch_tool"),
        ("Patch tool: pair id in both files", "pair_id"),
        ("Patch tool: both files or none, damaged ELF", "patch_files"),
        ("Start-up: wlan's own code accepts our module", "start_up"),
        ("No floating point instructions", "no_float"),
        ("Firmware loading, byte for byte", "firmware_load"),
        ("Firmware loader as a whole, and unexpected chip memory", "firmware_whole"),
        ("Security details parser, 2,500 cases against the original", "parser"),
        ("Parser: direct callers", "parser_other_callers"),
        ("Parser: hosted networks judge clients as the original", "parser_hosted"),
        ("Network list for nifm, 1,500 cases", "scan"),
        ("Not WPA3-only: same requests as the original", "stock_joins"),
        ("WPA3 join, with and without H2E", "joins"),
        ("Passwords WPA3 can't use here", "bad_passwords"),
        ("WPA3 -> WPA2 -> WPA3", "changes_of_network"),
        ("WPA3 -> WEP keeps its key", "wep_after_wpa3"),
        ("WPA3 -> another mode", "mode_change"),
        ("Every request to the chip fails once", "failures"),
        ("The chip does not know our setting", "unknown_to_chip"),
        ("Missing or unexpected connection objects", "wrong_connection"),
        ("wlan's real network choice to connected, one pass", "whole_connection"),
        ("Our events: good, bad, late, foreign", "events"),
        ("Events left over from an earlier attempt, and unconfirmed successes", "late_events"),
        ("Events passed on to the original handler", "passed_on"),
        ("All other events: same as the original", "other_events"),
        ("Key messages from the network", "key_messages"),
        ("Choice of sleep mode", "sleep_mode"),
        ("Chip restarted", "reload"),
        ("Together with the chip code and the simulated router", "with_chip"),
        ("Stack use", "stack"),
        ("Channels 149-165 off: nothing new in main", "channels_off"),
        ("Channels on: nine firmware bytes and one hook, listed and checked", "channels_patch"),
        ("Channels on: firmware loading, byte for byte", "channels_load"),
        ("Channels on: no hosting from 5745 MHz, all else as the original", "channels_host"),
        ("Channels on: what the caller of a refused hosting gets", "channels_host_caller"),
        ("Channels on: joining and scanning on 149-165", "channels_join_scan"),
        ("Channels on: the firmware's regulatory code, per factory code", "channels_profiles"),
    ]

    def run(self, name):
        """Returns None or why it failed."""
        try:
            getattr(self, name)()
        except (AssertionError, UcError, StopIteration, wlan_patch.Refused, struct.error) as e:
            return str(e) or type(e).__name__


def breaks(t, symbols):
    """Deliberate faults, to show that the tests notice them: (what, test that must fail, changed copy of the tests)."""
    def without(site):
        return t.changed(t.at(site), t.original_at(t.at(site)))

    hosted = t.changed(t.at(0x96070), wlan_patch.branch(t.at(0x96070), symbols["hook_parse_rsn"], True))
    first, text = t.our_code()
    begin = symbols["send_plan"] - first
    # the last instruction in send_plan that stores a zero byte
    wipe = [i for i in range(begin, text.index(bytes.fromhex("c0035fd6"), begin), 4)
            if struct.unpack_from("<I", text, i)[0] & 0xFFC0001F == 0x3800001F
            or struct.unpack_from("<I", text, i)[0] & 0xFFE0FC1F == 0x3820681F][-1] + first

    for what, test, change in [
        ("one wrong byte in the chip code", "firmware_load", t.changed(symbols["chip_code"] + 9000, b"\x5A")),
        *([("no module header", "start_up", t.changed(symbols["module_header"], b"MOD1", b"MOD0"))]
          if "module_header" in symbols else []),
        ("parser hook missing", "parser", without(0x34CB0)),
        ("parser hook missing in the status text", "parser_other_callers", without(0x2A68C)),
        ("parser hook missing in the protection check", "parser_other_callers", without(0x2A768)),
        ("parser hook missing in the network choice", "parser_other_callers", without(0x3E7A8)),
        ("parser hook missing, seen by the whole connection", "whole_connection", without(0x34CB0)),
        ("parser hook also used while hosting", "parser_hosted", hosted),
        ("mode hook missing", "mode_change", without(0x62DEC)),
        ("key message hook missing", "key_messages", without(0x22EB0)),
        ("sleep hook missing", "sleep_mode", without(0xE4620)),
        ("scan hook missing", "scan", without(0x17AF0)),
        ("connect hook missing", "joins", without(0x6299C)),
        ("second connect hook missing", "failures", without(0x629BC)),
        ("pre-join hook missing", "joins", without(0x665AC)),
        ("event hook missing", "events", without(0x62D80)),
        ("firmware hook missing", "firmware_load", without(0x1000C4)),
        ("connect hook returns at once", "stock_joins",
         t.changed(symbols["hook_associate"], bytes.fromhex("c0035fd6"))),
        ("password not wiped", "joins", t.changed(wipe, bytes.fromhex("1f2003d5"))),
        ("hosting hook missing", "channels_host", dict(on=(t.change(t.on[0], t.at(HOST_SITE), t.original_at(t.at(HOST_SITE))), t.on[1]))),
    ]:
        if test in [name for _, name in t.LIST]:
            other = copy.copy(t)
            vars(other).update(change)
            other.deepest = {}
            yield what, test, other


def build(paths, files, on):
    """The tests object of one process. Every process makes its own: emulators can't be passed on."""
    main_path, driver_elf, chip_elf = paths
    t = Tests(Path(main_path).read_bytes(), files["main"], files["subsdk0"], chip_elf, (on["main"], on["subsdk0"]))
    t.main_path, t.driver_elf = main_path, driver_elf
    _, t.symbols = wlan_patch.load_driver(driver_elf)
    return t


def start_worker(factory, args):
    global worker, faults
    worker = factory(*args)
    faults = None


def run_test(name):
    """Returns (why it failed or None, stack depths)."""
    worker.deepest = {}
    return worker.run(name), worker.deepest


def run_fault(index):
    global faults
    faults = faults or list(breaks(worker, worker.symbols))
    _, name, broken = faults[index]
    return broken.run(name)


def outcome(future):
    """The result of a job, or what went wrong with the job itself."""
    try:
        return True, future.result()
    except Exception as e:  # anything unexpected must count as a failure, not end the run silently
        return False, f"{type(e).__name__}: {e}"


def run_all(factory, args):
    """Runs all tests and faults of the object that factory(*args) makes. Returns how many failed."""
    t = factory(*args)
    failed, passed, deepest = 0, set(), {}
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1), initializer=start_worker,
                             initargs=(factory, args)) as pool:
        jobs = [(title, name, pool.submit(run_test, name)) for title, name in t.LIST]
        for title, name, job in jobs:
            ran, result = outcome(job)
            problem = result[0] if ran else result
            deepest.update(result[1] if ran else {})
            failed += problem is not None
            if problem is None:
                passed.add(name)
            print("ok  " if problem is None else "FAIL", title, *(["-", problem] if problem else []), flush=True)
        faults = [(what, name) for what, name, _ in breaks(t, t.symbols)]
        # A fault only counts if its test passes without it.
        jobs = [(what, pool.submit(run_fault, i) if name in passed else None)
                for i, (what, name) in enumerate(faults)]
        for what, job in jobs:
            ran, problem = outcome(job) if job else (True, None)
            noticed = ran and bool(problem)
            failed += not noticed
            print("ok  " if noticed else "FAIL", f"Noticed: {what}" if noticed else f"NOT NOTICED: {what}",
                  *([] if ran else ["-", problem]), flush=True)
    print("deepest stack use, patched / original:", ", ".join(f"{k} {a} / {b}" for k, (a, b) in deepest.items()))
    return failed


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    paths = sys.argv[1:]
    files = wlan_patch.run(*paths, say=lambda *_: None)
    on = wlan_patch.run(*paths, say=lambda *_: None, channels_149=True)
    failed = run_all(build, (paths, files, on))
    sys.exit(f"{failed} failed" if failed else 0)


if __name__ == "__main__":
    main()
