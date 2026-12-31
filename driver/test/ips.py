#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests the IPS file of tools/ips_patch.py: applied as Atmosphere does, then wlan's own code runs in an emulator.

  py -3.12 ips.py main

The checks are those of the options --80mhz and --channels-149 (width.py and emulate.py), here without any subsdk0.
"main" is the file from your own console's wlan ExeFS, of HOS 20.3.0 or 23.6.0. For 23.6.0 the hosting function itself is
tested. Joining and scanning are not touched there, and the chip firmware is the same as in 20.3.0. Nothing is written.
"""
import struct, sys

import channels, emulate, width
from wlan import Wlan, wlan_patch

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


class Wlan23(Wlan):
    """wlan of 23.6.0, only for the function that starts hosting: it needs no run-time linking."""

    def at(self, address):
        return address  # host23 names the places of 23.6.0 itself

    def start_up(self):
        pass

    def stub_all(self):
        pass


def host23(w, band, channel, mode, result=0):
    """As Tests.host in emulate.py, for 23.6.0."""
    calls = []

    def softap(context, settings):
        data = w.r(settings, 132)
        calls.append((struct.unpack_from("<I", data, 112)[0], data))
        return result
    w.stub(0xB1A80, lambda: 0)  # logging
    w.stub(0x168C0, lambda: 0)
    w.stub(0x14DC0, softap)
    params = w.alloc(0x84, b"<")
    w.w(params, struct.pack("<HHIB", band, channel, 2437, 1))
    w.w32(params + 12, mode)
    w.w(params + 0x5C, bytes([len(emulate.SSID)]) + emulate.SSID)
    w.next = params + 0x100
    return w.call(0xE5C20, 0, params) & 0xFFFFFFFF, calls


def hosting23(raw, patched):
    s, w = Wlan23(raw), Wlan23(patched)
    refused, own = set(), 0
    for band in (2400, 5000, 6000, 0, 5001, 1):
        for channel in (0, 1, 6, 13, 14, 36, 48, 64, 100, 140, 144, 148, 149, 153, 157, 161, 165, 166, 177, 233, 0xFFFF):
            for mode in (11, 10, 8, 0, 5):
                plain, ours = host23(s, band, channel, mode), host23(w, band, channel, mode)
                own += plain == (0, [])
                if mode != 5 and band and channel and emulate.frequency(band, channel) >= 5745:
                    assert plain[0] == 1 and plain[1][0][0] == emulate.frequency(band, channel)
                    assert ours == (0, []), (band, channel, mode, ours[0])
                    refused.add((band, channel))
                else:
                    assert ours == plain, (band, channel, mode)
    assert own, "the original refuses some requests in the same way"
    assert {(5000, c) for c in channels.NEW20} <= refused and not [c for c in refused if c[0] == 5000 and c[1] <= 144]
    for case in ((2400, 6, 10), (5000, 36, 8), (5000, 140, 0)):
        assert host23(w, *case, result=-1) == host23(s, *case, result=-1)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    raw = open(sys.argv[1], "rb").read()
    v = ips_patch.check(raw)
    print("     wlan of HOS", v.hos)
    before, after, patched = apply(raw, ips_patch.build(v))

    # Which bytes differ: exactly those of the two options, except that the hook leads to the code in main.
    differ = {i for i in range(len(before)) if before[i] != after[i]}
    site, wide = v.site, {at + i for at, *_ in v.wide for i in range(2)}
    guard = range(v.guard, v.guard + len(ips_patch.guard_code(v)))
    table = {i - wlan_patch.FIRMWARE + v.firmware for i in emulate.CHANNEL_BYTES}
    assert differ - set(guard) - set(range(site, site + 4)) == wide | table
    text = wlan_patch.read_nso(raw)[1][0][1]
    assert len(text) <= guard.start and guard.stop <= up(len(text)) and not any(before[len(text):up(len(text))])
    print("ok   Only the intended bytes differ, and the added code is in unused space")

    for at, old, _, _ in ips_patch.changes(v):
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

    header, segments, zeroed = wlan_patch.read_nso(patched)
    if v.hos == "20.3.0":
        hosting = checks_20_3_0(raw, patched)
    else:
        a, b = (m[v.firmware:v.firmware + wlan_patch.FIRMWARE_SIZE] for m in (before, after))
        assert before.count(b"U1\0\0JP\0\0" + struct.pack("<i", 928) + b"JP\0\0") == 1
        channels.check(a, b, {"U0": ("XT", 963), "U1": ("JP", 928), "U2": ("US", 836), "U4": ("CN", 953)})
        print("ok   Channels: U1 gets 149-165 at 7.5 dBm at most, other codes as before")
        hosting = hosting23
        hosting(raw, patched)
        print("ok   Channels: no local play hosting from 5745 MHz on, otherwise as in the original")

    # Faults that the hosting test must notice.
    for what, at, data in (("no guard", site, bytes.fromhex(v.original)),
                           ("limit 5825", v.guard + 16, bytes.fromhex("21d88252")),
                           ("never refuses", v.guard + 24, bytes.fromhex("1f2003d5"))):
        code = bytearray(segments[0][1])
        assert code[at:at + 4] != data
        code[at:at + 4] = data
        broken = wlan_patch.write_nso(header, [(0, bytes(code))] + segments[1:], zeroed, b"")
        try:
            hosting(raw, broken)
        except AssertionError:
            print("ok   Noticed:", what)
        else:
            sys.exit(f"NOT NOTICED: {what}")


def checks_20_3_0(raw, patched):
    """Everything about 80 MHz and the channels. Returns the hosting test."""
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

    return lambda a, b: emulate.Tests(a, a, None, None, (b, None)).channels_host()


if __name__ == "__main__":
    main()
