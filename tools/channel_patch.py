#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Allow 5 GHz channels 149-165 in the JP/1 profile of the Switch's Wi-Fi firmware, at its own 7.5 dBm.

  py -3 channel_patch.py firmware.bin out.bin

The input is the 7.35.252.108 image, stock or with other patches that leave these bytes alone. It is never
changed. The output contains Nintendo's and Cypress's firmware: never share or commit it.

wlan_patch.py --channels-149 does this to the copy inside wlan and also stops local play hosting on these channels.
This tool alone has no such guard: it is for looking at the firmware, not for a console.
The table format is reverse-engineered, see docs/components/channel_patch.md.
"""
import sys

BASE, LENGTH = 0x180000, 583641  # the stock image; our own chip code is only ever added after it

# address, original bytes, new bytes, what it is. Whole records are compared; only the marked bytes differ.
CHANGES = [
    # Channel set 2 (36-48, 52-144, 149-177). Besides the locale below only US/0 uses it, which gets narrower.
    (0x1DAD7C, "0309111a", "030c1919", "channel set 2: 36-140, 149-165"),
    # 5 GHz locale 18, used by JP/1 only: valid set 6 -> 2, both 7.5 dBm limits from 36-140 to 36-177.
    (0x1DBAFE, "0601ff011e0c00011e0c07", "0201ff011e0d00011e0d07", "5 GHz locale 18"),
    # 5 GHz HT locale 18, used by JP/1 only: 20 and 40 MHz to 36-177, 80 MHz from 42-122 to 42-171.
    (0x1DB1E9, "04011e0c0505011e0c0508011e0305", "04011e0d0505011e0d0508011e0405", "5 GHz HT locale 18"),
]


def changed_bytes():
    """[(address, original as hex, new as hex, what)] for every run of bytes that really differs."""
    runs = []
    for address, original, new, what in CHANGES:
        old, new = bytes.fromhex(original), bytes.fromhex(new)
        start = None
        for i in range(len(old) + 1):
            differs = i < len(old) and old[i] != new[i]
            if differs and start is None:
                start = i
            elif not differs and start is not None:
                runs.append((address + start, old[start:i].hex(), new[start:i].hex(), what))
                start = None
    return runs


def patch(firmware):
    if len(firmware) < LENGTH:
        raise ValueError("the image is too short")
    out = bytearray(firmware)
    for address, original, new, what in CHANGES:
        at, old, new = address - BASE, bytes.fromhex(original), bytes.fromhex(new)
        if len(old) != len(new) or firmware[at:at + len(old)] != old:
            raise ValueError(f"unexpected bytes at {address:#x} ({what})")
        out[at:at + len(new)] = new
    return bytes(out)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    firmware = open(sys.argv[1], "rb").read()
    try:
        out = patch(firmware)
    except ValueError as e:
        sys.exit(f"Not patched: {e}")
    with open(sys.argv[2], "xb") as f:  # never overwrite
        f.write(out)
    changed = sum(a != b for a, b in zip(firmware, out))
    print(f"{changed} bytes changed, size unchanged ({len(out)} bytes)")


if __name__ == "__main__":
    main()
