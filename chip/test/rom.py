#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests the ROM reader build of the chip code (romdump.h) against a ROM of random bytes.

  py -3.12 chip/test/rom.py firmware.bin chip/build/wpa3-rom.elf chip/build/wpa3-diag.elf
"""
import os, random, struct, sys

from emulate import Chip
from unicorn import UC_HOOK_MEM_READ

MAGIC, LIMIT, SIZE, STATUS, RECORD = 0x3147524E, 0xB0000, 0xA0000, 32, 388


def ask(c, params, buf, length=None, action=0, shared=False):
    """A get with an argument, as the firmware's ioctl code passes it. shared: the argument lies in the answer buffer,
    behind the name, as for a real request. Returns (result, the whole buffer)."""
    _, ctx, doiovar, _ = c.modules["nx_wpa3"]
    name = b"switch_sec_cfg\0"
    if shared:
        out = c.put((name + params).ljust(len(buf), b"\0") if len(buf) >= len(name + params) else buf)
        src = out + len(name)
    else:
        out, src = c.put(buf + b"\xEE" * 16), c.put(params)
    length = len(buf) if length is None else length
    before = c.r(out + len(buf), 16)
    rc = c.call(doiovar, ctx, 0, action, 0, src, len(params), out, length, 0, 0)
    assert c.r(out + len(buf), 16) == before, "wrote behind the answer"
    return struct.unpack("<i", struct.pack("<I", rc))[0], c.r(out, len(buf))


def request(address, length, magic=MAGIC):
    return struct.pack("<III", magic, address, length)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    firmware = open(sys.argv[1], "rb").read()
    rom_chip, diag = Chip(firmware, sys.argv[2]), Chip(firmware, sys.argv[3])
    for c in (rom_chip, diag):
        c.start()

    # Every other request: as the diagnostic build.
    for c in (rom_chip, diag):
        assert c.configure(password=b"correct horse battery") == 0
    same = [lambda c: c.iovar(0, bytes(STATUS)), lambda c: c.iovar(0, bytes(STATUS + RECORD)),
            lambda c: c.iovar(0, bytes(8)), lambda c: c.iovar(2, bytes(8)), lambda c: c.configure(op=0),
            lambda c: ask(c, b"", bytes(STATUS)), lambda c: ask(c, request(0, 64, MAGIC + 1), bytes(1024)),
            lambda c: ask(c, request(0, 64)[:11], bytes(1024)), lambda c: ask(c, request(0, 64), bytes(STATUS), action=2),
            lambda c: c.iovar(0, bytes(STATUS))]
    for i, what in enumerate(same):
        assert what(rom_chip) == what(diag), i
    print("ok   Without the request's magic number, everything answers as the diagnostic build does")

    c = rom_chip
    rom = os.urandom(0xC0000)
    c.uc.mem_write(0, rom[:0x100000])  # after start: the stubs below are not called by a ROM read
    reads = []
    c.uc.hook_add(UC_HOOK_MEM_READ, lambda uc, kind, at, size, value, _: reads.append((at, size)), begin=0, end=0x17FFFF)

    def good(address, length, extra=0, **how):
        reads.clear()
        buf = b"\xAB" * (length + extra)
        rc, out = ask(c, request(address, length), buf, **how)
        assert rc == 0 and out[:length] == rom[address:address + length], (hex(address), length, rc)
        if not how.get("shared"):
            assert out[length:] == buf[length:], "more than asked for"
        assert reads == [(a, 4) for a in range(address, address + length, 4)], (hex(address), length, reads[:4])

    for address, length in ((0, 4), (0, 8), (4, 1008), (0, 1024), (SIZE - 160, 160), (SIZE - 4, 4), (LIMIT - 4, 4),
                            (LIMIT - 1024, 1024)):
        good(address, length)
        good(address, length, extra=32)
    for _ in range(100):
        length = 4 * random.randrange(1, 257)
        good(4 * random.randrange(0, (LIMIT - length) // 4 + 1), length)
    for address, length in ((0, 1008), (0x1000, 1024), (8, 4), (8, 32)):
        good(address, length, extra=max(0, 32 - length), shared=True)
    print("ok   The bytes of the ROM, word by word, also when the argument lies in the answer buffer")

    for address, length, have, want in (
            (1, 4, 1024, -2), (2, 4, 1024, -2), (0, 1, 1024, -2), (0, 6, 1024, -2), (0, 0, 1024, -2),
            (0, 1028, 2048, -2), (0, 0xFFFFFFFC, 1024, -2), (LIMIT, 4, 1024, -2), (LIMIT - 4, 8, 1024, -2),
            (LIMIT - 1020, 1024, 1024, -2), (0x180000, 4, 1024, -2), (0xFFFFFFFC, 4, 1024, -2),
            (0xFFFFFC00, 1024, 1024, -2), (0x80000000, 1024, 1024, -2), (0, 1024, 1020, -14), (0, 8, 4, -14)):
        reads.clear()
        buf = b"\xAB" * have
        rc, out = ask(c, request(address, length), buf)
        assert rc == want and out == buf and not reads, (hex(address), length, rc, reads[:2])
    print("ok   Unaligned, too long, too short and outside 0..0xB0000: refused, nothing read or written")


if __name__ == "__main__":
    main()
