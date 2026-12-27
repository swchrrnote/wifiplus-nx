#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests the ROM reader build (driver/rom.c). Run emulate.py on the same ELF for everything else.

  py -3.12 rom.py main ../build/subsdk0-rom.elf ../../chip/build/wpa3-rom.elf ../build/subsdk0.elf
      ../../chip/build/wpa3.elf

"main" is the compressed file from your own console's wlan ExeFS. Nothing is written. Requests go on to the real ROM
reader chip code, which runs in its own emulator with a ROM of random bytes.
"""
import importlib.util, os, struct, sys
from pathlib import Path

from wlan import Wlan, wlan_patch

SITE, AFTER, REPLY = 0xE5C1C, 0xE5C28, 44
PAGE, CHUNK, SIZE, DATA, FAILED = 36, 1008, 0xA0000, 0x3152584E, 0x4652584E


def load(name, path):
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Rom:
    """The chip: the ROM reader chip code, over a ROM of random bytes."""

    def __init__(self, main_path, elf):
        path = Path(__file__).parents[2] / "chip" / "test"
        self.emulate = load("chip_emulate", path / "emulate.py")
        sys.modules["emulate"] = self.emulate
        self.asker = load("chip_rom", path / "rom.py")
        _, segments, _ = wlan_patch.read_nso(open(main_path, "rb").read())
        at = wlan_patch.FIRMWARE - segments[2][0]
        self.chip = self.emulate.Chip(segments[2][1][at:at + wlan_patch.FIRMWARE_SIZE], elf)
        self.chip.start()
        self.rom = os.urandom(SIZE)
        self.chip.uc.mem_write(0, self.rom)
        self.scratch = self.chip.next

    def get(self, params, length):
        self.chip.next = self.scratch  # the emulator never frees
        return self.asker.ask(self.chip, params, bytes(length), shared=True)


class Console:
    def __init__(self, files, chip, ifidx=0):
        self.w = w = Wlan(files["main"], files.get("subsdk0"))
        w.objects(ifidx)
        self.ifidx, self.chip, self.asked, self.failure, self.opening = ifidx, chip, [], None, False
        self.glue, self.message, self.data = w.alloc(0x1000), w.alloc(0x50), w.alloc(REPLY + 16, b"\xEE")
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
        w.stub(0x6FA70, lambda a, b, c, d, e: w.w(d, bytes(e)))
        w.stub(0x6F570, lambda a, b, c, d, e, f: 0)
        result = w.call(0x62DC0, w.drv, 1, 1, 0)
        sent = list(w.iovars)
        w.stub(0x6FA70, lambda a, b, c, d, e: self.other())
        w.stub(0x6F570, lambda a, b, c, d, e, f: self.other())
        w.stub(0x6F440, lambda a, b, c, d, e, f, g: self.get_with(a, b, c, d, e, f, g))
        w.iovars.clear()
        return result, sent

    def other(self):
        raise AssertionError("another request to the chip")

    def get_with(self, wl, name, arg, arg_len, buf, n, ifidx):
        assert (wl, ifidx & 0xFFFFFFFF) == (self.w.wl, self.ifidx) and self.w.text(name) == "switch_sec_cfg"
        arg = self.w.r(arg, arg_len)
        magic, address, length = struct.unpack("<III", arg)
        assert magic == 0x3147524E and length == n <= CHUNK and arg_len + 15 <= n, (length, n)
        self.asked.append((address, length))
        request = (b"switch_sec_cfg\0" + arg).ljust(n, b"\0")
        self.w.w(buf, request)  # wlan writes the request there first
        if self.failure == "untouched":
            return 0
        if self.failure:
            self.w.w(buf, b"\x77" * n)
            return self.failure
        rc, answer = self.chip.get(arg, n)
        if rc == 0:
            self.w.w(buf, answer)
        return rc

    def ask(self):
        w = self.w
        w.w(self.data, b"\xEE" * (REPLY + 16))
        w.w32(self.message + 0x40, 0x1234)
        w.run(SITE, AFTER, x20=self.message, x21=self.glue)
        assert w.r(self.data + REPLY, 16) == b"\xEE" * 16, "wrote behind the reply"
        return w.r32(self.message + 0x40), w.r(self.data, REPLY)

    def page(self, rom, offset):
        result, reply = self.ask()
        want = struct.pack("<II", DATA, offset) + rom[offset:offset + PAGE].ljust(PAGE, b"\0")
        assert (result, reply) == (0, want), (hex(offset), result, reply.hex())


def test(files, stock, chip):
    rom = chip.rom
    for ifidx in (0, 1):
        c, s = Console(files, chip, ifidx), Console(stock, chip, ifidx)
        s.open_mode()
        assert c.ask() == (0x26B, b"\xEE" * REPLY) and not c.asked, "no chip known yet"
        a, b = c.open_mode(), Console(stock, chip, ifidx).open_mode()
        assert a == b, "opening a mode must send the same as the original"
        for offset in range(0, 3 * CHUNK, PAGE):  # three chunks: one request each, pages across none of their ends
            c.page(rom, offset)
        assert c.asked == [(0, CHUNK), (CHUNK, CHUNK), (2 * CHUNK, CHUNK)], c.asked

        # not connected: as the original, the chip is not asked, and the place is kept
        c.asked.clear()
        for state, sub in ((0, 0), (3, 1), (3, 3), (2, 2), (4, 2), (19, 10)):
            c.state(state, sub), s.state(state, sub)
            assert c.ask() == s.ask() == (0x26B, b"\xEE" * REPLY)
        c.state(3, 2)
        assert not c.asked
        c.page(rom, 3 * CHUNK)

        # a failed chunk: reported for its offset, which stays until a request works
        for offset in range(3 * CHUNK + PAGE, 4 * CHUNK, PAGE):
            c.page(rom, offset)
        for failure, value in ((-23, -23), ("untouched", -1000), (-1, -1)):
            c.failure = failure
            result, reply = c.ask()
            assert result == 0 and reply == struct.pack("<IIi", FAILED, 4 * CHUNK, value).ljust(REPLY, b"\0"), reply.hex()
        c.failure = None
        c.page(rom, 4 * CHUNK)

        # opening a mode starts again from 0
        c.open_mode()
        c.asked.clear()
        c.page(rom, 0)
        assert c.asked == [(0, CHUNK)]
        c.w.w64(c.message + 8, 0)  # no reply buffer
        c.w.run(SITE, AFTER, x20=c.message, x21=c.glue)

    # the whole ROM, and round again
    c = Console(files, chip)
    c.open_mode()
    got = bytearray()
    for offset in range(0, SIZE, PAGE):
        result, reply = c.ask()
        assert (result, reply[:8]) == (0, struct.pack("<II", DATA, offset)), (hex(offset), reply.hex())
        got += reply[8:]
    assert bytes(got[:SIZE]) == rom and got[SIZE:] == bytes(len(got) - SIZE)
    assert c.asked == [(at, min(CHUNK, SIZE - at)) for at in range(0, SIZE, CHUNK)], (len(c.asked), c.asked[-2:])
    assert c.asked[-1] == (SIZE - 160, 160)
    c.page(rom, 0)
    c.page(rom, PAGE)


def main():
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    main_path, rom_elf, chip_elf, normal_elf, normal_chip = sys.argv[1:]
    quiet = lambda *_: None
    ours = wlan_patch.run(main_path, rom_elf, chip_elf, say=quiet)
    normal = wlan_patch.run(main_path, normal_elf, normal_chip, say=quiet)
    a, b = (wlan_patch.read_nso(files["main"])[1] for files in (ours, normal))
    firmware = range(wlan_patch.FIRMWARE, wlan_patch.FIRMWARE + wlan_patch.FIRMWARE_SIZE)  # checked by emulate.py
    places = {at + i & ~3 for (at, x), (_, y) in zip(a, b) for i in range(len(x)) if x[i] != y[i] and at + i not in firmware}
    assert places == {0x62DEC, 0xE5C24}, [hex(p) for p in places]
    print("ok   Outside the chip firmware, only two instructions of wlan differ from the normal build")
    stock = {"main": open(main_path, "rb").read()}
    test(ours, stock, Rom(main_path, chip_elf))
    print("ok   Command 120: ROM pages in order through the real chip code, chunk ends, failure and retry, end and again")
    try:
        test(normal, stock, Rom(main_path, chip_elf))
    except AssertionError:
        print("ok   Noticed: the normal build has no ROM pages")
    else:
        sys.exit("FAIL not noticed")


if __name__ == "__main__":
    main()
