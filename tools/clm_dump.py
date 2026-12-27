#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""List the regulatory profiles inside Nintendo's BCM4356 firmware image.

  py -3 clm_dump.py brcmfmac4356-pcie.bin

Works only on build 7.35.252.108: table addresses are fixed, so the image is checked first.
The table format is reverse-engineered, see docs/findings/channels.md.
"""
import hashlib, struct, sys

BASE, REGISTRY = 0x180000, 0x1DB830
SHA256 = "32a16e7b4391ccd248d3677c17cde940f398aaaaa6163571fcbff2bbee026ade"

d = open(sys.argv[1], "rb").read() if len(sys.argv) == 2 else sys.exit(__doc__)
if hashlib.sha256(d).hexdigest() != SHA256:
    sys.exit("Unknown firmware image: this is not the known 7.35.252.108 build")


def u32(addr):
    return struct.unpack_from("<I", d, addr - BASE)[0]


reg = [u32(REGISTRY + 4 * i) for i in range(16)]
ranges = [tuple(d[a - BASE:a - BASE + 2]) for a in range(reg[2], reg[4] - 1, 2)]

sets, pos = [], reg[4] - BASE  # length-prefixed lists of range indices
while pos < reg[11] - BASE and d[pos]:
    n = d[pos]
    sets.append(d[pos + 1:pos + 1 + n])
    pos += 1 + n


def locales(addr, count):
    out, a = [], addr - BASE
    for _ in range(count):
        valid, n_eirp = d[a], d[a + 3]
        a += 4 + 2 * n_eirp + 1
        n = d[a]
        a += 1
        out.append((valid, [tuple(d[a + 3 * i:a + 3 * i + 3]) for i in range(n)]))
        a += 3 * n
    return out


count, table = u32(reg[10]), u32(reg[10] + 4) - BASE
profiles = [d[table + 9 * i:table + 9 * i + 9] for i in range(count)]
span = lambda i: "%d-%d" % ranges[i]
print(f"{'profile':<8} {'band':<5} {'channels':<26} power limit per rule")
for band, word, field in (("2.4", 6, 3), ("5", 7, 4)):
    table_ = locales(reg[word], 1 + max(p[field] for p in profiles if p[field] < 0x80))
    for p in profiles:
        name = f"{p[:2].decode('latin1')}/{p[2]}"
        if p[field] >= len(table_):
            print(f"{name:<8} {band:<5} none")
            continue
        valid, rules = table_[p[field]]
        limits = ", ".join(f"{q / 4:g} dBm on {span(c)}" for q, c, _ in rules)
        print(f"{name:<8} {band:<5} {', '.join(span(i) for i in sets[valid]):<26} {limits}")
