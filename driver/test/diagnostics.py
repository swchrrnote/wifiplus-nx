#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests what the diagnostic build adds (driver/diag.c). Run emulate.py on the same ELF for everything else.

  py -3.12 diagnostics.py main ../build/subsdk0-diag.elf ../../chip/build/wpa3-diag.elf ../build/subsdk0.elf
      ../../chip/build/wpa3.elf

"main" is the compressed file from your own console's wlan ExeFS. Nothing is written.
"""
import importlib.util, struct, sys
from pathlib import Path

from wlan import BASE, Wlan, sec_status, wlan_patch

SITE, AFTER, DATA_SIZE = 0xE5C1C, 0xE5C28, 0x2C
SETTINGS = {"chanspec": 0xE06A, "vhtmode": 1, "nmode": 1, "ampdu_ba_wsize": 64, "ampdu_mpdu": 0xFFFFFFFF, "amsdu": 1}
STATION = bytes(range(1, 181))
ADDRESS = bytes.fromhex("06aabbccddee")
PAGES, WPA_AUTH = 19, 0x80
RECORD_SIZE, RXLOG_PAGE = 380, 8  # struct rxlog_record (chip/rxlog.h), and its first page
RECORD = struct.pack("<IHH", 0x314C5852, 3, RECORD_SIZE) + bytes(i % 251 for i in range(RECORD_SIZE - 8))
COUNTERS = ("txampdu", "txmpdu", "rxampdu", "rxmpdu", "txaddbareq", "rxaddbaresp", "rxaddbareq", "txaddbaresp", "noba")
# Text as Broadcom's "dump ampdu" gives it, with names that only contain the ones we look for.
DUMP = (b"AMPDU Tx counters:\ntxampdu 120 txmpdu 1500 txmpduperampdu 13 noba 7 (06:aa:bb:cc:dd:ee)\n"
        b"txaddbareq 4 rxaddbaresp 3 AMPDU Rx counters:\nrxampdu 400 rxmpdu 9000 rxaddbareq 2 txaddbaresp 1\n\0")
COUNTS = (120, 1500, 400, 9000, 4, 3, 2, 1, 7)


class Console:
    """wlan with its command thread's objects, and a chip that answers reads. Any write to the chip is an error."""

    def __init__(self, files, ifidx=0):
        self.w = w = Wlan(files["main"], files.get("subsdk0"))
        w.objects(ifidx)
        self.ifidx, self.fail, self.reads = ifidx, {}, []
        self.dump = DUMP
        self.record = RECORD  # what the diagnostic chip puts after its status; empty for a chip without it
        self.status, self.wpa_auth = sec_status(), WPA_AUTH  # what the chip says about WPA3
        self.glue, self.message, self.data = w.alloc(0x1000), w.alloc(0x50), w.alloc(DATA_SIZE + 16, b"\xEE")
        w.w64(self.message + 8, self.data)
        w.stub(0xB0F54, lambda: 0)  # wlan's log
        self.state(3, 2)

    def state(self, state, sub):
        self.w.w32(self.glue + 0x318, state)
        self.w.w32(self.glue + 0x31C, sub)

    def open_mode(self):
        w = self.w
        for address in (0x69920, 0xFA7E0):
            w.stub(address, lambda: 0)
        w.stub(0x6F650, lambda: -1)
        w.stub(0x6D4B0, lambda: 1)
        self.opening = True
        result = w.call(0x62DC0, w.drv, 1, 1, 0)
        self.opening = False
        sent = list(w.iovars)
        # wrapped, because the emulator passes as many registers as the function names, and "self" is none
        w.stub(0x6F570, lambda a, b, c, d, e, f: self.ioctl(a, b, c, d, e, f))
        w.stub(0x6FA70, lambda a, b, c, d, e: self.get(a, b, c, d, e))
        w.stub(0x6F440, lambda a, b, c, d, e, f, g: self.get_with(a, b, c, d, e, f, g))
        w.iovars.clear()
        return result, sent

    def get(self, wl, name, ifidx, buf, n):
        name = self.w.text(name)
        if self.opening:
            return self.w.w(buf, bytes(n))
        assert (wl, ifidx & 0xFFFFFFFF, n) == (self.w.wl, self.ifidx, 32 + RECORD_SIZE if name == "switch_sec_cfg" else 4)
        self.reads.append(name)
        if name in self.fail:
            self.w.w(buf, b"\x77" * n)  # a failed request can leave anything
            return self.fail[name]
        if name == "switch_sec_cfg":
            assert self.w.r(buf + 32, n - 32) == bytes(n - 32), "leftovers that could be read as a record"
            self.w.w(buf, self.status + self.record)
        else:
            self.w.w32(buf, self.wpa_auth if name == "wpa_auth" else SETTINGS[name])

    def get_with(self, wl, name, arg, arg_len, buf, n, ifidx):
        name = self.w.text(name)
        assert (wl, ifidx & 0xFFFFFFFF, n) == (self.w.wl, self.ifidx, 1500 if name == "dump" else 512)
        self.reads.append(name)
        arg = self.w.r(arg, arg_len)
        assert arg == {"bw_cap": struct.pack("<I", 1), "sta_info": ADDRESS, "dump": b"ampdu\0"}[name]
        if name == "dump":
            assert self.w.r(buf, n) == bytes(n), "leftovers that could be read as text"
        self.w.w(buf, name.encode() + b"\0" + arg)  # wlan writes the request there first
        if name in self.fail:
            return self.fail[name]
        self.w.w(buf, self.dump if name == "dump" else
                 struct.pack("<I", 7) if name == "bw_cap" else STATION.ljust(512, b"\x77"))

    def ioctl(self, wl, command, buf, n, write, ifidx):
        if self.opening:
            return 0
        assert (wl, write & 0xFFFFFFFF, ifidx & 0xFFFFFFFF) == (self.w.wl, 0, self.ifidx), "a write to the chip"
        self.reads.append(command)
        if command in self.fail:
            return self.fail[command]
        value = {12: struct.pack("<I", 1733), 23: ADDRESS, 85: struct.pack("<I", 2)}[command]
        assert n == len(value)
        self.w.w(buf, value)

    def ask(self):
        """Command 120 through the place in wlan that handles it. Returns (result, reply)."""
        w = self.w
        w.w(self.data, b"\xEE" * (DATA_SIZE + 16))
        w.run(SITE, AFTER, x20=self.message, x21=self.glue)
        assert w.r(self.data + DATA_SIZE, 16) == b"\xEE" * 16, "wrote behind the reply"
        reply = w.r(self.data, DATA_SIZE)
        assert ADDRESS not in reply, "the router's address was sent"
        return w.r32(self.message + 0x40), reply


def report(c, first_failed=0, no_station=0, no_security=0, no_count=0, no_rxlog=0):
    pages = []
    for page in range(PAGES):
        result, reply = c.ask()
        magic, number, count, failed = struct.unpack_from("<IBBH", reply)
        assert (result, magic, number, count) == (0, 0x314C584E, page, PAGES), (result, reply.hex())
        want = {0: first_failed, 6: no_security, 7: no_count}.get(page, no_rxlog if page >= RXLOG_PAGE else no_station)
        assert failed == want, (page, failed)
        pages.append(reply[8:])
    c.rxlog = b"".join(pages[RXLOG_PAGE:])
    return struct.unpack("<9I", pages[0]), b"".join(pages[1:6]), pages[6], struct.unpack("<9I", pages[7])


def counting(c):
    """The counters in odd texts: only whole names followed by a whole number count."""
    cut = b"txampdu 5 ".ljust(1500 - len(b"txmpdu 66"), b".") + b"txmpdu 66"  # fills the buffer, no zero at its end
    for text, want in (
            (DUMP.replace(b"rxmpdu 9000", b"").replace(b"noba 7", b""), {n: v for n, v in zip(COUNTERS, COUNTS)
                                                                        if n not in ("rxmpdu", "noba")}),
            (b"atxampdu 1 txampdu_x 2 txampduperampdu 3 txampdu: 4 txampdu 5 txmpdu=6\0", {"txampdu": 4, "txmpdu": 6}),
            (b"txampdu 12abc txmpdu -1 rxampdu x rxmpdu 4294967297 noba", {"rxmpdu": 1}),
            (b"txampdu 1\0 txmpdu 2", {"txampdu": 1}),
            (cut, {"txampdu": 5})):
        c.dump = text
        missing = sum(1 << i for i, n in enumerate(COUNTERS) if n not in want)
        assert report(c, no_count=missing)[3] == tuple(want.get(n, 0) for n in COUNTERS), text[:40]
    # None of the four main ones: the result and the first words of the text, but nothing that could be an address.
    for text, hint in ((b"\0", b""), (b"AMPDU Tx counters:\ntxa 1 txm 2 and much more text\0", b"AMPDU Tx counters: txa 1 txm 2 a"),
                       (b"sta 06:aa:bb:cc:dd:ee txa 1\0", b"sta "), (b"\x01\x7ftx: 5 a:b\0", b"  tx: 5 "),
                       (b"sta 06-aa-bb-cc-dd-ee\0", b"sta "), (b"mac 06aabbccddee\0", b"mac "),
                       (b"txaddbareq 4 noba 7\0", b"txaddbareq 4 noba 7"), (b"x" * 1500, b"x" * 32),
                       (b"a name that is 30 letters long 06:aa:bb:cc:dd:ee\0", b"a name that is 30 letters long ")):
        c.dump = text
        got = report(c, no_count=0x81FF)[3]
        assert got[0] == 0 and struct.pack("<8I", *got[1:]).rstrip(b"\0") == hint, (text, struct.pack("<8I", *got[1:]))
    c.dump = DUMP


def chip_status(main_path, chip_elf):
    """The status as the real chip code gives it: after a WPA3 handshake with a simulated router, and after "clear"."""
    path = str(Path(__file__).parents[2] / "chip" / "test")
    sys.path.insert(0, path)
    spec = importlib.util.spec_from_file_location("chip_emulate", path + "/emulate.py")
    chip_test = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(chip_test)
    _, segments, _ = wlan_patch.read_nso(open(main_path, "rb").read())
    at = wlan_patch.FIRMWARE - segments[2][0]
    chip = chip_test.Chip(segments[2][1][at:at + wlan_patch.FIRMWARE_SIZE], chip_elf)
    chip.start()
    password = b"correct horse battery"
    assert chip.configure(password=password) == 0
    ap = chip_test.sae(chip, password)
    way = chip_test.router.FourWay(8, ap.pmk, chip_test.AP, chip_test.OWN)
    assert chip.eapol(way.m1()) == 1
    way.on_m2(chip.sent.pop()[1])
    assert chip.eapol(way.m3()) == 1 and way.on_ack(chip.sent.pop()[1])
    secured = chip.iovar(0, bytes(32))[1]
    record = chip.iovar(0, bytes(32 + RECORD_SIZE))[1]
    assert record[:32] == secured and struct.unpack_from("<IHH", record, 32) == (0x314C5852, 3, RECORD_SIZE)
    assert chip.configure(op=0) == 0
    return secured, chip.iovar(0, bytes(32))[1]


def test(files, stock, chip=()):
    for ifidx in (0, 1):
        c, s = Console(files, ifidx), Console(stock, ifidx)
        s.open_mode()
        assert c.ask() == (0x26B, b"\xEE" * DATA_SIZE) and not c.reads, "no chip known yet"
        a, b = c.open_mode(), Console(stock, ifidx).open_mode()
        assert a == b, "opening a mode must send the same as the original"
        for _ in range(2):  # twice: the pages start again
            values, station, security, counts = report(c)
            assert counts == COUNTS, counts
            assert security == c.status + struct.pack("<I", WPA_AUTH), security.hex()
            assert values == (*SETTINGS.values(), 7, 1733, 2), values
            assert c.rxlog == RECORD.ljust(11 * 36, b"\0"), "the record, not passed on as it is"
            assert station == STATION[:16] + bytes(6) + STATION[22:], "rates, without the router's address"
        assert not c.w.iovars, "a request that changes something"

        # not connected, or another mode: exactly as the original, and the chip is not asked
        c.reads.clear()
        for state in range(20):
            for sub in range(11):
                if (state, sub) != (3, 2):
                    c.state(state, sub), s.state(state, sub)
                    assert c.ask() == s.ask() == (0x26B, b"\xEE" * DATA_SIZE), (state, sub)
        assert not c.reads
        c.state(3, 2), s.state(3, 2)
        assert s.ask() == (0x26B, b"\xEE" * DATA_SIZE), "the original has no answer when connected either"

        for bit, name in enumerate([*SETTINGS, "bw_cap", 12, 85]):  # each value can fail alone
            c.fail = {name: -23}
            report(c, first_failed=1 << bit)
        c.fail = {"dump": -23}
        assert report(c, no_count=0x81FF)[3] == (2**32 - 23,) + (0,) * 8
        c.fail = {}
        counting(c)
        c.fail = {"sta_info": -23}
        assert report(c, no_station=1)[1] == bytes(180), "leftovers sent after a failed request"
        for name, missing, want in (("switch_sec_cfg", 1, bytes(32) + struct.pack("<I", WPA_AUTH)),
                                    ("wpa_auth", 2, c.status + bytes(4))):
            c.fail = {name: -23}
            assert report(c, no_security=missing, no_rxlog=missing & 1)[2] == want, "leftovers after a failed request"
            assert c.rxlog == (bytes(396) if missing == 1 else RECORD.ljust(396, b"\0"))
        c.fail = {}
        c.record = b""  # the normal chip code: a status only
        report(c, no_rxlog=1)
        assert c.rxlog == bytes(396)
        c.record = RECORD
        for c.status, c.wpa_auth in [(x, 0x80) for x in chip] + [(sec_status(keyed=0), 0xC0)]:
            assert report(c)[2] == c.status + struct.pack("<I", c.wpa_auth), "not passed on as it is"
        c.fail = {23: -5}  # a chip that doesn't answer: one request, then as the original
        c.reads.clear()
        c.w.w32(c.message + 0x40, 0)
        assert c.ask() == (0x26B, b"\xEE" * DATA_SIZE) and c.reads == [23]
        c.fail = {}
        c.ask(), c.ask()
        c.open_mode()  # a round that was not finished ends with the connection
        report(c)
        c.w.w64(c.message + 8, 0)  # no reply buffer
        c.w.run(SITE, AFTER, x20=c.message, x21=c.glue)


def main():
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    main_path, diag_elf, chip_elf, normal_elf, normal_chip = sys.argv[1:]
    quiet = lambda *_: None
    diag = wlan_patch.run(main_path, diag_elf, chip_elf, say=quiet)
    normal = wlan_patch.run(main_path, normal_elf, normal_chip, say=quiet)
    a, b = (wlan_patch.read_nso(files["main"])[1] for files in (diag, normal))
    firmware = range(wlan_patch.FIRMWARE, wlan_patch.FIRMWARE + wlan_patch.FIRMWARE_SIZE)  # checked by emulate.py
    places = {at + i & ~3 for (at, x), (_, y) in zip(a, b) for i in range(len(x)) if x[i] != y[i] and at + i not in firmware}
    assert places == {0x62DEC, 0xE5C24}, [hex(p) for p in places]
    print("ok   Outside the chip firmware, only two instructions of wlan differ from the normal build")
    stock = {"main": open(main_path, "rb").read()}
    secured, cleared = chip = chip_status(main_path, chip_elf)
    assert struct.unpack("<IHH8B4I", secured)[:3] == (0x43455353, 1, 32)
    assert (secured[10], secured[14], cleared[10], cleared[14]) == (8, 1, 0, 0), (secured.hex(), cleared.hex())
    assert ADDRESS not in secured and b"correct" not in secured
    print("ok   Real chip code: WPA3 and keyed after the handshake, neither after clear")
    test(diag, stock, chip)
    print("ok   Command 120: values, security, counters, privacy, failures, and as the original when not connected")
    try:
        test(normal, stock)
    except AssertionError:
        print("ok   Noticed: the normal build has no report")
    else:
        sys.exit("FAIL not noticed")


if __name__ == "__main__":
    main()
