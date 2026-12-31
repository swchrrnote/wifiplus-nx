#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Makes one IPS file with the 80 MHz fix and channels 149-165, for Atmosphere's exefs_patches.

  py -3 ips_patch.py main output_folder

"main" is the file from your own console's wlan ExeFS (HOS 20.3.0). It is only read, to check that every byte to be
replaced is the expected one: Atmosphere itself does not check that. The IPS file holds only our changes, nothing of
Nintendo's, and needs no subsdk0. WPA3 can't be done this way.

exefs_patches also applies to sysMMC when that is started with Atmosphere. See docs/components/ips_patch.md.
"""
import os, struct, sys

import channel_patch, wlan_patch

NAME = "wlan_80mhz_channels149"
HEADER = 0x100              # Atmosphere counts from the start of the file, the module's addresses start after its header
GUARD = 0x120CB0            # in the zeroes between the end of the code (0x120ca4) and the next page (0x121000)
FREQUENCY, REFUSED = 0xB1130, 0xEFE68  # wlan's band and channel to MHz, and its own exit for "hosting not started"


def guard_code():
    """The same as hook_host_frequency in driver/start.S: no local play hosting on 5745 MHz and above."""
    at = GUARD + 24
    refuse = 0x54000002 | (REFUSED - at >> 2 & 0x7FFFF) << 5
    return b"".join((
        struct.pack("<2I", 0xA9BF7BFD, 0x910003FD),              # stp x29, x30, [sp, #-16]!; mov x29, sp
        wlan_patch.branch(GUARD + 8, FREQUENCY, True),           # bl FREQUENCY
        struct.pack("<3I", 0xA8C17BFD, 0x5282CE21, 0x6B01001F),  # ldp x29, x30, [sp], #16; mov w1, #5745; cmp w0, w1
        struct.pack("<2I", refuse, 0xD65F03C0)))                 # b.hs REFUSED; ret


def changes():
    """[(address in the module, original bytes, new bytes, what)], by address."""
    out = [(at, bytes.fromhex(old), bytes.fromhex(new), what) for at, old, new, what in wlan_patch.WIDE_CHANGES]
    (site, old, _, _, what), = wlan_patch.CHANNEL_HOOKS
    out.append((site, bytes.fromhex(old), wlan_patch.branch(site, GUARD, True), what))
    code = guard_code()
    out.append((GUARD, bytes(len(code)), code, "the code for that"))
    for at, old, new, what in channel_patch.changed_bytes():
        out.append((wlan_patch.FIRMWARE + at - channel_patch.BASE, bytes.fromhex(old), bytes.fromhex(new),
                    "channels 149-165, " + what))
    return sorted(out)


def check(raw):
    """Raises unless this is the wlan module that the changes are for."""
    header, segments, _ = wlan_patch.read_nso(raw)
    if header[0x40:0x60].hex() != wlan_patch.MODULE_ID + "00" * 12:
        raise wlan_patch.Refused("this is not main from wlan of HOS 20.3.0")
    image = bytearray()
    for at, data in segments:
        image += bytes(at - len(image)) + data  # the loader fills the gaps with zeroes too
    for at, old, _, what in changes():
        if image[at:at + len(old)] != old:
            raise wlan_patch.Refused(f"unexpected bytes at {at:#x} ({what})")


def build():
    out = b"PATCH"
    for at, _, new, _ in changes():
        assert HEADER + at != 0x454F46  # would read as the end mark
        out += struct.pack(">I", HEADER + at)[1:] + struct.pack(">H", len(new)) + new
    return out + b"EOF"


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    folder = os.path.join(sys.argv[2], "atmosphere", "exefs_patches", NAME)
    path = os.path.join(folder, wlan_patch.MODULE_ID.upper() + ".ips")
    try:
        check(open(sys.argv[1], "rb").read())
        os.makedirs(folder, exist_ok=True)
        with open(path, "xb") as f:  # never overwrite
            f.write(build())
    except (wlan_patch.Refused, OSError) as e:
        sys.exit(f"Nothing written: {e}")
    for at, old, new, what in changes():
        print(f"{at:#08x}  {old.hex()} -> {new.hex()}  {what}")
    print(f"{path}: {len(build())} bytes")


if __name__ == "__main__":
    main()
