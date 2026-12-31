#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Makes an IPS file that adds WPA3 to the Switch's Wi-Fi module, for Atmosphere's exefs_patches. No subsdk0, no loader.

  py -3 wpa3_ips.py main output_folder [../driver/build/ips-<version>.elf [../chip/build/wpa3.elf]]

"main" is the file from your own console's wlan ExeFS, of HOS 20.3.0 or 23.6.0. It is only read, to check that it is
exactly the known one: Atmosphere itself does not check that. The IPS file holds only our code, which includes parts by
Bruno St John (docs/credits.md), and nothing of Nintendo's. It is licensed GPL-2.0-only: offer its source with it.

The code goes into space in main that wlan doesn't use, see docs/components/wpa3_ips.md. Never use this file together
with a patched main and subsdk0 from wlan_patch.py. It also applies to sysMMC when that is started with Atmosphere.
"""
import hashlib, os, struct, sys
from dataclasses import dataclass

import chip_patch, ips_patch, wlan_patch
from wlan_patch import Refused, branch

NAME = "wlan_wpa3"  # folder in exefs_patches


@dataclass(frozen=True)
class Version:
    image: str      # SHA-256 of the module as it lies in memory, without the zeroed data
    bss_call: int   # the only call to the function whose place our code takes
    sites: dict     # our function: the places that must lead to it


VERSIONS = {
    "20.3.0": Version("cff5f061465a49c04f9a009e791afd5d619103f825ef9e52ce53bcf7249ea98d", 0x56B00, {
        "hook_parse_rsn": (0x2A68C, 0x2A768, 0x3E7A8, 0x34CB0), "hook_receive_eapol": (0x22EB0,),
        "hook_scan_copy": (0x17AF0,), "hook_associate": (0x6299C, 0x629BC), "hook_before_join": (0x665AC,),
        "hook_chip_event": (0x62D80,), "hook_wake_on_wlan": (0xE4620,), "hook_set_mode": (0x62DEC,),
        "hook_firmware_loaded": (0x1000C4,)}),
    "23.6.0": Version("421c6c373ea0c4f0f9c890aea0fe534be546698356c96ab2c79a89df2dfbfedb", 0x5508C, {
        "hook_parse_rsn": (0x30B20, 0x30BE8, 0x414E8, 0x37C50), "hook_receive_eapol": (0x299C0,),
        "hook_scan_copy": (0x1630C,), "hook_associate": (0x60E18, 0x60E3C), "hook_before_join": (0x64B28,),
        "hook_chip_event": (0x612D0,), "hook_wake_on_wlan": (0xDFBA4,), "hook_set_mode": (0x6133C,),
        "hook_firmware_loaded": (0xFEA94,)}),
}
# What each place calls or jumps to in the original. hook_receive_eapol replaces a function's first instruction instead.
ORIGINALS = {
    "hook_parse_rsn": "wlan_parse_rsn", "hook_scan_copy": "wlan_memcpy", "hook_associate": "wlan_associate",
    "hook_before_join": "wlan_set_wep_key", "hook_chip_event": "wlan_handle_event",
    "hook_wake_on_wlan": "wlan_wake_on_wlan", "hook_set_mode": "wlan_set_mode_param",
    "hook_firmware_loaded": "wlan_free",
}
FAILED = bytes.fromhex("00008012")  # mov w0, #-1


def changes(image, v, firmware, driver, symbols, chip_elf):
    """[(address in the module, original bytes, new bytes, what)], by address. Raises if anything is not as expected."""
    (text_at, text), (rodata_at, rodata), (_, data) = driver
    if data:
        raise Refused("our module needs initial values, which an IPS file can't give it")
    areas = ((text_at, text, symbols["free_text"], symbols["free_text_end"]),
             (rodata_at, rodata, symbols["free_rodata_end"] - 0x3C00, symbols["free_rodata_end"]))
    for at, part, begin, end in areas:
        if not begin <= at < at + len(part) <= end:
            raise Refused("our code is outside its space")
    if image[v.bss_call:v.bss_call + 4] != branch(v.bss_call, symbols["free_text"], True):
        raise Refused("the space for our code belongs to another function")
    out = [(v.bss_call, FAILED, 'the supplicant command "BSS" answers "failed"'),
           (text_at, text, "our code"), (rodata_at, rodata, "our constants and the chip code")]

    for name, sites in v.sites.items():
        for site in sites:
            old = image[site:site + 4]
            if name == "hook_receive_eapol":
                ours, link = symbols["wlan_receive_eapol"], False
                if text[ours - text_at:][:8] != old + branch(ours + 4, site + 4, False):
                    raise Refused(f"our code does not continue correctly at {site:#x}")
            else:
                link = old[3] >> 7 == 1  # a call, not a jump
                if old != branch(site, symbols[ORIGINALS[name]], link):
                    raise Refused(f"unexpected instruction at {site:#x}")
            out.append((site, branch(site, symbols[name], link), name))

    try:
        code, chip_symbols = chip_patch.load_elf(chip_elf)
    except SystemExit as e:
        raise Refused(e) from None
    stock = image[firmware:firmware + wlan_patch.FIRMWARE_SIZE]
    whole = chip_patch.patch(stock, code, chip_symbols)
    if rodata[symbols["chip_code"] - rodata_at:symbols["chip_code_end"] - rodata_at] != whole[len(stock):]:
        raise Refused("our module contains a different chip code. Build chip/ and then driver/ again")
    for site, _, name, _ in chip_patch.HOOKS:
        at = site - chip_patch.BASE
        out.append((firmware + at, whole[at:at + 4], f"chip firmware {site:#x}: {name}"))
    return [(at, image[at:at + len(new)], new, what) for at, new, what in sorted(out)]


def check_changes(image, firmware, chip_elf, listed):
    """The listed places must not overlap, and must give the chip firmware exactly as chip_patch.py makes it."""
    after, end = bytearray(image), 0
    for at, _, new, what in listed:
        if at < end:
            raise Refused(f"two changes overlap at {at:#x} ({what})")
        after[at:at + len(new)] = new
        end = at + len(new)
    size = wlan_patch.FIRMWARE_SIZE
    code, symbols = chip_patch.load_elf(chip_elf)
    if after[firmware:firmware + size] != chip_patch.patch(image[firmware:firmware + size], code, symbols)[:size]:
        raise Refused("the chip firmware would be wrong")


def run(raw, driver_elf=None, chip_elf=None):
    """Returns (the known version from ips_patch.py, list of changes, IPS file)."""
    known, image = ips_patch.read(raw)
    v = VERSIONS[known.hos]
    if hashlib.sha256(image).hexdigest() != v.image:
        raise Refused(f"this is not the original main from wlan of HOS {known.hos}")
    here = os.path.dirname(os.path.abspath(__file__))
    driver_elf = driver_elf or os.path.join(here, "..", "driver", "build", f"ips-{known.hos}.elf")
    chip_elf = chip_elf or os.path.join(here, "..", "chip", "build", "wpa3.elf")
    driver, symbols = wlan_patch.load_driver(driver_elf)
    listed = changes(image, v, known.firmware, driver, symbols, chip_elf)
    check_changes(image, known.firmware, chip_elf, listed)
    return known, listed, ips_patch.make([(at, new) for at, _, new, _ in listed])


def main():
    if not 3 <= len(sys.argv) <= 5:
        sys.exit(__doc__)
    try:
        known, listed, ips = run(open(sys.argv[1], "rb").read(), *sys.argv[3:])
        path = ips_patch.write(sys.argv[2], NAME, known.module, ips)
    except (Refused, ValueError, KeyError, OSError) as e:
        sys.exit(f"Nothing written: {e}")
    except (struct.error, IndexError, OverflowError) as e:  # what reading a cut or damaged ELF ends in
        sys.exit(f"Nothing written: an input file is damaged ({e})")
    print(f"wlan of HOS {known.hos}")
    for at, old, new, what in listed:
        print(f"{at:#08x}  {old.hex()} -> {new.hex()}  {what}" if len(new) < 9 else f"{at:#08x}  {len(new)} bytes  {what}")
    print(f"{path}: {len(ips)} bytes, sha256 {hashlib.sha256(ips).hexdigest()}")


if __name__ == "__main__":
    main()
