#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests the IPS file of tools/ips_patch.py: applied as Atmosphere does, then wlan's own code runs in an emulator.

  py -3.12 ips.py main

The checks are those of the options --80mhz and --channels-149 (width.py and emulate.py), here without any subsdk0.
"main" is the file from your own console's wlan ExeFS. Nothing is written.
"""
import sys

import emulate, width
from wlan import wlan_patch

import channel_patch, ips_patch


def up(n):
    return n + 0xFFF & ~0xFFF


def apply(raw, ips):
    """Atmosphere 1.12.3, ldr_process_creation.cpp and patcher_api.cpp: segments, zeroed gaps, then the patches."""
    header, segments, zeroed = wlan_patch.read_nso(raw)
    end = up(segments[2][0] + len(segments[2][1]) + zeroed)
    memory = bytearray(end)
    for at, data in segments:
        memory[at:at + len(data)] = data
    before = bytes(memory)
    assert ips[:5] == b"PATCH"
    at = 5
    while ips[at:at + 3] != b"EOF":
        offset, size = int.from_bytes(ips[at:at + 3], "big"), int.from_bytes(ips[at + 3:at + 5], "big")
        assert size and offset >= 0x100 and offset - 0x100 + size <= end
        memory[offset - 0x100:offset - 0x100 + size] = ips[at + 5:at + 5 + size]
        at += 5 + size
    assert at + 3 == len(ips)
    # The loader makes whole pages of code executable, so the module's code may as well reach the end of its page.
    new = [(a, bytes(memory[a:a + (up(len(d)) if i == 0 else len(d))])) for i, (a, d) in enumerate(segments)]
    return before, bytes(memory), wlan_patch.write_nso(header, new, zeroed, b"")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    raw = open(sys.argv[1], "rb").read()
    ips_patch.check(raw)
    before, after, patched = apply(raw, ips_patch.build())

    # Which bytes differ: exactly those of the two options, except that the hook leads to the code in main.
    differ = {i for i in range(len(before)) if before[i] != after[i]}
    site, wide = emulate.HOST_SITE, wlan_patch.WIDE_CHANGES[0][0]
    guard = range(ips_patch.GUARD, ips_patch.GUARD + len(ips_patch.guard_code()))
    assert differ - set(guard) - set(range(site, site + 4)) == {wide, wide + 1} | set(emulate.CHANNEL_BYTES)
    text = wlan_patch.read_nso(raw)[1][0][1]
    assert len(text) <= guard.start and guard.stop <= up(len(text)) and not any(before[len(text):up(len(text))])
    print("ok   Only the intended bytes differ, and the added code is in unused space")

    for at, old, _, _ in ips_patch.changes():
        if at < len(text):
            bad = [(a, bytearray(d)) for a, d in wlan_patch.read_nso(raw)[1]]
            bad[0][1][at] ^= 1
            header, _, zeroed = wlan_patch.read_nso(raw)
            try:
                ips_patch.check(wlan_patch.write_nso(header, bad, zeroed, b""))
            except wlan_patch.Refused:
                continue
            raise AssertionError(f"changed byte at {at:#x} not noticed")
    print("ok   The tool refuses a module with other bytes")

    # The width: 80 MHz for station mode on an OLED, nothing else.
    stock, fixed = width.test(raw), width.test(patched)
    for debug in (0, 1):
        param, sent = fixed["aula", debug]
        assert param == "prod_model=aula" and width.width(sent[1, 1]) == [(2, 1), (1, 7)]
        assert sum(x != y for x, y in zip(stock["aula", 0][1][1, 1], sent[1, 1])) == 1
        assert all(sent[m] == stock["aula", 0][1][m] for m in width.MODES[1:])
        assert fixed["nx", debug][1] == stock["nx", debug][1]
    print("ok   80 MHz: only the 5 GHz width of station mode changes, only on an OLED")

    t = emulate.Tests(raw, raw, None, None, (patched, None))
    assert t.new_on().memory[:len(t.firmware)] == channel_patch.patch(t.firmware)
    print("ok   Channels: the chip gets exactly the intended table")
    for name, what in (("channels_profiles", "U1 gets 149-165 at 7.5 dBm at most, other codes as before"),
                       ("channels_join_scan", "joining and scanning there as in the original"),
                       ("channels_host", "no local play hosting from 5745 MHz on, otherwise as in the original"),
                       ("channels_host_caller", "a refused start is answered like the original's own refusals")):
        getattr(t, name)()
        print("ok   Channels:", what)

    # Faults that the hosting test must notice.
    header, segments, zeroed = wlan_patch.read_nso(patched)
    guard_at, original = ips_patch.GUARD, bytes.fromhex("b804ff97")
    for what, at, data in (("no guard", site, original), ("limit 5825", guard_at + 16, bytes.fromhex("21d88252")),
                           ("never refuses", guard_at + 24, bytes.fromhex("1f2003d5"))):
        code = bytearray(segments[0][1])
        assert code[at:at + 4] != data
        code[at:at + 4] = data
        broken = wlan_patch.write_nso(header, [(0, bytes(code))] + segments[1:], zeroed, b"")
        try:
            emulate.Tests(raw, raw, None, None, (broken, None)).channels_host()
        except AssertionError:
            print("ok   Noticed:", what)
        else:
            sys.exit(f"NOT NOTICED: {what}")


if __name__ == "__main__":
    main()
