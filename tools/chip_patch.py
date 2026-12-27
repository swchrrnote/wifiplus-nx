#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Add the WPA3 code to a copy of the Switch's Wi-Fi firmware, on the PC, for checking.

  py -3 chip_patch.py firmware.bin ../chip/build/wpa3.elf out.bin

The input must be the exact 7.35.252.108 image. It is never changed. The output contains Nintendo's
and Cypress's firmware: never share or commit it.

Hook addresses and original bytes come from Bruno St John's ios-on-switch-lmao, see docs/credits.md.
"""
import hashlib, struct, sys

BASE, PAYLOAD, LIMIT = 0x180000, 0x20E7DC, 16384
SHA256 = "32a16e7b4391ccd248d3677c17cde940f398aaaaa6163571fcbff2bbee026ade"

# address, how it is redirected, function in our code, original bytes
HOOKS = [
    (0x1E006C, "call", "wpa3_heap_init", "fff796fd"),
    (0x1E8F3A, "call", "wpa3_early_attach", "fef775fd"),
    (0x1E9B8E, "jump", "wpa3_attach", "204611b0"),
    (0x1A7D0C, "call", "switch_a3_rx_entry", "f5f774f9"),
    (0x1A6C8C, "call", "switch_a3_auth_tx_hook", "82f670ff"),
    (0x19BF52, "call", "switch_a3_eapol_rx_hook", "eff7abfc"),
    (0x1EA03C, "pointer", "switch_a3_rsn_build_hook", "41e31900"),
    (0x1EA040, "pointer", "switch_a3_rsn_calc_hook", "93e31900"),
    (0x1EA054, "pointer", "switch_a3_rsn_parse_hook", "89eb0200"),
]
# Only in the diagnostic chip build (wpa3-diag.elf), which has this function.
DIAG_HOOKS = [(0x19D180, "jump", "rxlog_entry", "fdf704ba")]


def hooks(symbols):
    return HOOKS + (DIAG_HOOKS if "rxlog_entry" in symbols else [])


def branch(site, target, link):
    """Thumb-2 BL (link) or B.W, from the Arm ARMv7-R manual."""
    offset = target - (site + 4)
    if offset % 2 or not -(1 << 24) <= offset < 1 << 24:
        raise ValueError(f"branch from {site:#x} to {target:#x} is out of range")
    s = offset < 0
    j1, j2 = (not (offset >> 23 & 1) ^ s), (not (offset >> 22 & 1) ^ s)
    high = 0xF000 | s << 10 | offset >> 12 & 0x3FF
    low = (0xD000 if link else 0x9000) | j1 << 13 | j2 << 11 | offset >> 1 & 0x7FF
    return struct.pack("<HH", high, low)


def load_elf(path):
    """Returns (loaded bytes at PAYLOAD including zeroed data, {symbol: address})."""
    d = open(path, "rb").read()
    if d[:7] != b"\x7fELF\x01\x01\x01" or struct.unpack_from("<H", d, 18)[0] != 40:
        sys.exit(f"{path} is not a 32-bit Arm ELF file")
    phoff, shoff = struct.unpack_from("<II", d, 28)
    phnum, _, shnum = struct.unpack_from("<HHH", d, 44)
    image = bytearray()
    for i in range(phnum):
        kind, offset, vaddr, _, filesz, memsz = struct.unpack_from("<6I", d, phoff + 32 * i)
        if kind != 1 or not memsz:
            continue
        start = vaddr - PAYLOAD
        if start < 0:  # headers the linker placed before our code
            offset, filesz, memsz, start = offset - start, filesz + start, memsz + start, 0
        image.extend(bytes(max(0, start + memsz - len(image))))
        image[start:start + filesz] = d[offset:offset + filesz]
    symbols = {}
    for i in range(shnum):
        _, kind, _, _, offset, size, link, _, _, _ = struct.unpack_from("<10I", d, shoff + 40 * i)
        if kind == 2:
            names = struct.unpack_from("<I", d, shoff + 40 * link + 16)[0]
            for at in range(offset, offset + size, 16):
                name, value = struct.unpack_from("<II", d, at)
                end = d.index(b"\0", names + name)
                symbols[d[names + name:end].decode()] = value
    return bytes(image), symbols


def patch(firmware, code, symbols):
    if hashlib.sha256(firmware).hexdigest() != SHA256:
        raise ValueError("this is not the known 7.35.252.108 firmware")
    if symbols["wpa3_island_start"] != PAYLOAD or symbols["wpa3_island_end"] - PAYLOAD != len(code):
        raise ValueError("the code was linked for a different address or size")
    if len(code) > LIMIT:
        raise ValueError("the code is too large")
    out = bytearray(firmware) + bytes(PAYLOAD - BASE - len(firmware)) + code
    for site, kind, name, original in hooks(symbols):
        at, target = site - BASE, symbols[name] & ~1
        if firmware[at:at + 4].hex() != original:
            raise ValueError(f"unexpected bytes at {site:#x}")
        if not PAYLOAD <= target < PAYLOAD + len(code):
            raise ValueError(f"{name} is outside our code")
        out[at:at + 4] = struct.pack("<I", target | 1) if kind == "pointer" else branch(site, target, kind == "call")
    return bytes(out)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    firmware = open(sys.argv[1], "rb").read()
    code, symbols = load_elf(sys.argv[2])
    try:
        out = patch(firmware, code, symbols)
    except (ValueError, KeyError) as e:
        sys.exit(f"Not patched: {e}")
    changed = [i for i in range(len(firmware)) if out[i] != firmware[i]]
    allowed = {site - BASE + i for site, *_ in hooks(symbols) for i in range(4)}
    if not set(changed) <= allowed:
        sys.exit("Not written: something outside the hooks changed")
    with open(sys.argv[3], "xb") as f:  # never overwrite
        f.write(out)
    print(f"original {len(firmware)} bytes, patched {len(out)} bytes, our code {len(code)} bytes")
    print(f"{len(hooks(symbols))} hooks, {len(changed)} original bytes changed, none outside the hooks")
    print("sha256", hashlib.sha256(out).hexdigest())


if __name__ == "__main__":
    main()
