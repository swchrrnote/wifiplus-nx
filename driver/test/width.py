#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests the option --80mhz of wlan_patch.py: from wlan's start options to the width it asks the chip for.

  py -3.12 width.py main ../build/subsdk0.elf ../../chip/build/wpa3.elf

"main" is the compressed file from your own console's wlan ExeFS. Nothing is written.
"""
import struct, sys

from wlan import BASE, Wlan, signed, wlan_patch

SITE = wlan_patch.WIDE_CHANGES[0][0]
MODES = [(1, 1), (1, 2), (1, 3), (1, 4), (2, 0), (2, 1), (2, 2), (2, 3), (2, 4)]


def options(w, model, debug):
    """wlan's own code that starts the supplicant. Returns the options it passes."""
    seen = []

    def start(count, options, out):
        seen.append([w.text(p) for p in struct.unpack(f"<{count}Q", w.r(options, 8 * count))])

    def print_text(to, size, form, value):
        w.w(to, (w.text(form) % w.text(value)).encode()[:size - 1] + b"\0")
    w.stub(0x147A0, start)
    w.stub(0x10A80, print_text)
    w.stub(0xDF6AC, lambda settings: debug)
    for address in (0xB0350, 0xE9358, 0xE9360, 0x146E0, 0x14710):
        w.stub(address, lambda: 0)
    got = lambda offset: struct.unpack("<Q", w.r(BASE + offset, 8))[0]
    w.w(got(0x170548), struct.pack("<Q", w.alloc(0x1000)))  # the state object
    w.w(got(0x1704C0), b"\1")  # its settings are loaded
    config = w.put(b"wlan0".ljust(16, b"\0") + b"bcmdhd".ljust(20, b"\0") + model.encode().ljust(12, b"\0"))
    w.call(0xEF620, w.alloc(1), config)
    assert len(seen) == 1
    return seen[0]


def parsed(w, options):
    """What wlan's own option parser reads from them: {letter: value}."""
    pointers = [w.put(o.encode() + b"\0") for o in options]
    list_, letters = w.put(struct.pack(f"<{len(pointers) + 1}Q", *pointers, 0)), BASE + 0x121310
    value = struct.unpack("<Q", w.r(BASE + 0x16FEE0, 8))[0]
    out = {}
    while (letter := signed(w.call(0x118580, len(pointers), list_, letters))) >= 0:
        out[chr(letter)] = w.text(struct.unpack("<Q", w.r(value, 8))[0]) if chr(letter) in "iDCp" else True
    return out


def requests(w, param, mode):
    """Opens a mode on a fresh driver object that got this parameter, or none. Returns all requests to the chip."""
    w.objects()
    w.w32(w.wl + 0x1101C, 1)  # as wlan sets it when the interface is created
    if param:
        w.call(0x62650, w.drv, w.put(param.encode() + b"\0"))
    for address in (0x69920, 0xFA7E0):
        w.stub(address, lambda: 0)
    w.stub(0x6F650, lambda: -1)
    w.stub(0x6D4B0, lambda: 1)
    w.iovars.clear()
    assert w.call(0x62DC0, w.drv, *mode, 0) == 0
    return list(w.iovars)


def width(sent):
    return [struct.unpack("<II", n[3]) for n in sent if n[:2] == ("set", "bw_cap")]


def test(main, subsdk0=None):
    """Returns {(model, debug): requests} of a whole start, for station mode."""
    out = {}
    for model in ("aula", "nx"):
        for debug in (0, 1):
            w = Wlan(main, subsdk0)
            given = options(w, model, debug)
            read = parsed(w, given)
            assert sorted(given[1:]) == sorted(["-iwlan0", "-Dbcmdhd", "-C/data/misc/wifi/wlan0", "-K" if debug else "",
                                                "-pprod_model=" + model]), given
            assert [read[k] for k in "iDC"] == ["wlan0", "bcmdhd", "/data/misc/wifi/wlan0"] and ("K" in read) == bool(debug)
            out[model, debug] = read.get("p"), {mode: requests(w, read.get("p"), mode) for mode in MODES}
    return out


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    paths = sys.argv[1:]
    said = []
    off = wlan_patch.run(*paths, say=lambda *_: None)
    on = wlan_patch.run(*paths, say=said.append, wide=True)
    a, b = (wlan_patch.read_nso(files["main"])[1] for files in (off, on))
    places = {at + i & ~3 for (at, x), (_, y) in zip(a, b) for i in range(len(x)) if x[i] != y[i]}
    assert places == {SITE} and wlan_patch.read_nso(off["subsdk0"])[1] == wlan_patch.read_nso(on["subsdk0"])[1]
    assert sum(f"{SITE:#08x}" in line for line in said) == 1 and any("--80mhz is ON" in line for line in said)
    print("ok   One instruction differs, and it is listed")

    stock, fixed = test(open(paths[0], "rb").read()), test(on["main"], on["subsdk0"])
    assert test(off["main"], off["subsdk0"]) == stock
    print("ok   Without the option: the same as the original")
    assert stock["aula", 0][0] is None and stock["aula", 1][0] == "prod_model=aula"
    assert width(stock["aula", 0][1][1, 1]) == [(2, 1), (1, 1)], "2.4 GHz and 5 GHz at 20 MHz"
    print("ok   The fault in the original: an OLED's model is not read, and 5 GHz is limited to 20 MHz")
    for debug in (0, 1):
        param, sent = fixed["aula", debug]
        assert param == "prod_model=aula" and width(sent[1, 1]) == [(2, 1), (1, 7)], "5 GHz up to 80 MHz"
        different = [(x, y) for x, y in zip(stock["aula", 0][1][1, 1], sent[1, 1]) if x != y]
        assert len(sent[1, 1]) == len(stock["aula", 0][1][1, 1]) and len(different) == 1, different
        assert all(sent[m] == stock["aula", 0][1][m] for m in MODES[1:]), "local play and the other modes changed"
        assert fixed["nx", debug][1] == stock["nx", debug][1], "another model changed"
    # A station session, closed, then local play on the same driver object: nothing of the 80 MHz may stay.
    w = Wlan(on["main"], on["subsdk0"])
    requests(w, "prod_model=aula", (1, 1))
    w.iovars.clear()
    w.call(0x62E20, w.drv)
    assert width(w.iovars) == [(2, 1), (1, 1)], "closing a mode goes back to 20 MHz"
    w.iovars.clear()
    assert w.call(0x62DC0, w.drv, 1, 2, 0) == 0 and width(w.iovars) == [(2, 1), (1, 1)], "local play after 80 MHz"
    print("ok   With the option: only the 5 GHz width of station mode changes, only on an OLED")


if __name__ == "__main__":
    main()
