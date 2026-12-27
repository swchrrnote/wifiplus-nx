#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests what the diagnostic build adds (driver/diag.c). Run emulate.py on the same ELF for everything else.

  py -3.12 diagnostics.py main ../build/subsdk0-diag.elf ../../chip/build/wpa3.elf ../build/subsdk0.elf

"main" is the compressed file from your own console's wlan ExeFS. Nothing is written.
"""
import struct, sys

from wlan import BASE, Wlan, wlan_patch

SITE, AFTER, DATA_SIZE = 0xE5C1C, 0xE5C28, 0x2C
SETTINGS = {"chanspec": 0xE06A, "vhtmode": 1, "nmode": 1, "ampdu_ba_wsize": 64, "ampdu_mpdu": 0xFFFFFFFF, "amsdu": 1}
STATION = bytes(range(1, 181))
ADDRESS = bytes.fromhex("06aabbccddee")


class Console:
    """wlan with its command thread's objects, and a chip that answers reads. Any write to the chip is an error."""

    def __init__(self, files, ifidx=0):
        self.w = w = Wlan(files["main"], files.get("subsdk0"))
        w.objects(ifidx)
        self.ifidx, self.fail, self.reads = ifidx, {}, []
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
        assert (wl, ifidx & 0xFFFFFFFF, n) == (self.w.wl, self.ifidx, 4)
        self.reads.append(name)
        if name in self.fail:
            return self.fail[name]
        self.w.w32(buf, SETTINGS[name])

    def get_with(self, wl, name, arg, arg_len, buf, n, ifidx):
        name = self.w.text(name)
        assert (wl, ifidx & 0xFFFFFFFF, n) == (self.w.wl, self.ifidx, 512)
        self.reads.append(name)
        arg = self.w.r(arg, arg_len)
        assert arg == {"bw_cap": struct.pack("<I", 1), "sta_info": ADDRESS}[name]
        self.w.w(buf, name.encode() + b"\0" + arg)  # wlan writes the request there first
        if name in self.fail:
            return self.fail[name]
        self.w.w(buf, struct.pack("<I", 7) if name == "bw_cap" else STATION.ljust(512, b"\x77"))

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


def report(c, first_failed=0, no_station=0):
    pages = []
    for page in range(6):
        result, reply = c.ask()
        magic, number, count, failed = struct.unpack_from("<IBBH", reply)
        assert (result, magic, number, count) == (0, 0x314C584E, page, 6), (result, reply.hex())
        assert failed == (no_station if page else first_failed), (page, failed)
        pages.append(reply[8:])
    return struct.unpack("<9I", pages[0]), b"".join(pages[1:])


def test(files, stock):
    for ifidx in (0, 1):
        c, s = Console(files, ifidx), Console(stock, ifidx)
        s.open_mode()
        assert c.ask() == (0x26B, b"\xEE" * DATA_SIZE) and not c.reads, "no chip known yet"
        a, b = c.open_mode(), Console(stock, ifidx).open_mode()
        assert a == b, "opening a mode must send the same as the original"
        for _ in range(2):  # twice: the pages start again
            values, station = report(c)
            assert values == (*SETTINGS.values(), 7, 1733, 2), values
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
        c.fail = {"sta_info": -23}
        assert report(c, no_station=1)[1] == bytes(180), "leftovers sent after a failed request"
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
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main_path, diag_elf, chip_elf, normal_elf = sys.argv[1:]
    quiet = lambda *_: None
    diag = wlan_patch.run(main_path, diag_elf, chip_elf, say=quiet)
    normal = wlan_patch.run(main_path, normal_elf, chip_elf, say=quiet)
    a, b = (wlan_patch.read_nso(files["main"])[1] for files in (diag, normal))
    places = {at + i & ~3 for (at, x), (_, y) in zip(a, b) for i in range(len(x)) if x[i] != y[i]}
    assert places == {0x62DEC, 0xE5C24}, [hex(p) for p in places]
    print("ok   Only two instructions differ from the normal build")
    stock = {"main": open(main_path, "rb").read()}
    test(diag, stock)
    print("ok   Command 120: values, privacy, failures, and as the original when not connected")
    try:
        test(normal, stock)
    except AssertionError:
        print("ok   Noticed: the normal build has no report")
    else:
        sys.exit("FAIL not noticed")


if __name__ == "__main__":
    main()
