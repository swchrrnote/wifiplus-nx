#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Makes one IPS file with channels 149-165, and on HOS 20.3.0 the 80 MHz fix, for Atmosphere's exefs_patches.

  py -3 ips_patch.py main output_folder

"main" is the file from your own console's wlan ExeFS, of HOS 20.3.0 or 23.6.0 (which has 80 MHz already). It is only
read, to check that every byte to be replaced is the expected one: Atmosphere itself does not check that. The IPS file
holds only our changes, nothing of Nintendo's, and needs no subsdk0. WPA3 is a file of its own, see wpa3_ips.py. Both work together or alone.

exefs_patches also applies to sysMMC when that is started with Atmosphere. See docs/components/ips_patch.md.
"""
import os, struct, sys
from dataclasses import dataclass

import channel_patch, wlan_patch

HEADER = 0x100              # Atmosphere counts from the start of the file, the module's addresses start after its header
SITE, SITE_OLD = wlan_patch.CHANNEL_HOOKS[0][0], wlan_patch.CHANNEL_HOOKS[0][1]


@dataclass(frozen=True)
class Version:
    hos: str
    module: str     # module id
    name: str       # folder in exefs_patches
    site: int       # the call to `frequency` in the function that starts hosting
    original: str   # its bytes
    frequency: int  # wlan's function that turns band and channel into MHz
    refused: int    # its own way out for "hosting not started", from where it sets the result to 0
    guard: int      # our code, in the zeroes between the end of the module's code and the next page
    firmware: int   # the chip firmware, the same in both
    wide: tuple = ()


VERSIONS = {v.module: v for v in (
    Version("20.3.0", wlan_patch.MODULE_ID, "wlan_80mhz_channels149", SITE, SITE_OLD, 0xB1130, 0xEFE68, 0x120CB0,
            wlan_patch.FIRMWARE, tuple(wlan_patch.WIDE_CHANGES)),
    Version("23.6.0", "bfb3ab87653eafc76098dce8e2004da7c752b285", "wlan_channels149", 0xE5DD0, "1835ff97", 0xB3230,
            0xE5CBC, 0x122690, 0x175B80),
)}


def guard_code(v):
    """The same as hook_host_frequency in driver/start.S: no local play hosting on 5745 MHz and above."""
    at = v.guard + 24
    refuse = 0x54000002 | (v.refused - at >> 2 & 0x7FFFF) << 5
    return b"".join((
        struct.pack("<2I", 0xA9BF7BFD, 0x910003FD),              # stp x29, x30, [sp, #-16]!; mov x29, sp
        wlan_patch.branch(v.guard + 8, v.frequency, True),       # bl frequency
        struct.pack("<3I", 0xA8C17BFD, 0x5282CE21, 0x6B01001F),  # ldp x29, x30, [sp], #16; mov w1, #5745; cmp w0, w1
        struct.pack("<2I", refuse, 0xD65F03C0)))                 # b.hs refused; ret


def changes(v):
    """[(address in the module, original bytes, new bytes, what)], by address."""
    out = [(at, bytes.fromhex(old), bytes.fromhex(new), what) for at, old, new, what in v.wide]
    out.append((v.site, bytes.fromhex(v.original), wlan_patch.branch(v.site, v.guard, True),
                wlan_patch.CHANNEL_HOOKS[0][4]))
    code = guard_code(v)
    out.append((v.guard, bytes(len(code)), code, "the code for that"))
    for at, old, new, what in channel_patch.changed_bytes():
        out.append((v.firmware + at - channel_patch.BASE, bytes.fromhex(old), bytes.fromhex(new),
                    "channels 149-165, " + what))
    return sorted(out)


def read(raw):
    """Returns (version, the module as it lies in memory). Raises if the version is unknown."""
    header, segments, _ = wlan_patch.read_nso(raw)
    v = VERSIONS.get(header[0x40:0x54].hex())
    if not v or any(header[0x54:0x60]):
        raise wlan_patch.Refused("this is not main from wlan of HOS " + " or ".join(v.hos for v in VERSIONS.values()))
    image = bytearray()
    for at, data in segments:
        image += bytes(at - len(image)) + data  # the loader fills the gaps with zeroes too
    return v, bytes(image)


def check(raw):
    """Returns the version of this wlan module. Raises if it is unknown or has other bytes than expected."""
    v, image = read(raw)
    for at, old, _, what in changes(v):
        if image[at:at + len(old)] != old:
            raise wlan_patch.Refused(f"unexpected bytes at {at:#x} ({what})")
    return v


def make(records):
    """The IPS file for [(address in the module, new bytes)]."""
    out = b"PATCH"
    for at, new in records:
        assert HEADER + at != 0x454F46 and 0 < len(new) < 0x10000  # that offset would read as the end mark
        out += struct.pack(">I", HEADER + at)[1:] + struct.pack(">H", len(new)) + new
    return out + b"EOF"


def build(v):
    return make([(at, new) for at, _, new, _ in changes(v)])


def write(output, name, module, ips):
    """Writes the file where Atmosphere looks for it, below the output folder. Returns its path."""
    folder = os.path.join(output, "atmosphere", "exefs_patches", name)
    path = os.path.join(folder, module.upper() + ".ips")
    os.makedirs(folder, exist_ok=True)
    with open(path, "xb") as f:  # never overwrite
        f.write(ips)
    return path


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        v = check(open(sys.argv[1], "rb").read())
        path = write(sys.argv[2], v.name, v.module, build(v))
    except (wlan_patch.Refused, OSError) as e:
        sys.exit(f"Nothing written: {e}")
    print(f"wlan of HOS {v.hos}")
    for at, old, new, what in changes(v):
        print(f"{at:#08x}  {old.hex()} -> {new.hex()}  {what}")
    print(f"{path}: {len(build(v))} bytes")


if __name__ == "__main__":
    main()
