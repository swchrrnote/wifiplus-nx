#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Add WPA3 to a copy of the Switch's Wi-Fi module (wlan 20.3.0), on the PC.

  py -3 wlan_patch.py [--80mhz] [--channels-149] main ../driver/build/subsdk0.elf output_folder [../chip/build/wpa3.elf]

"main" is the compressed file from your own console's wlan ExeFS. It is never changed. Two files are written:
a patched "main" and our add-on module "subsdk0". Nothing is ever overwritten.
The output contains Nintendo's and Cypress's code: never share or commit it.

With build/subsdk0-diag.elf instead (and chip/build/wpa3-diag.elf, the default then), the probe app can also read the
real channel width and link rate.

With build/subsdk0-rom.elf (and chip/build/wpa3-rom.elf, the default then), the probe app can instead copy the Wi-Fi
chip's ROM to the SD card, once, for study on the PC. The copy holds Cypress's code: never share or commit it.

--80mhz lets an OLED use 5 GHz channels up to 80 MHz wide, as its driver was meant to. Without it the link stays at 20 MHz.
See docs/findings/speed.md.

--channels-149 is off by default. It lets a console with factory code U1 see and join 5 GHz channels 149-165, which
Nintendo does not declare for the EU OLED: using it is your own responsibility, see docs/components/channel_patch.md.

The NSO file format is documented by Switchbrew. The chip code is by Bruno St John, see docs/credits.md.
"""
import hashlib, os, struct, sys

import channel_patch, chip_patch

MODULE_ID = "f5c497999bf5524e86c76576a890a3066cc79e6f"
SEGMENTS = [  # name, address, size, SHA-256
    ("text", 0x0, 0x120CA4, "a898ffd2f1df98fd30f669e915ad979afcc1d0854fb16b8e7061a15fd0b508b0"),
    ("rodata", 0x121000, 0x46370, "4fd3967826f54e66e08a945b0f9dad44946622258f1eb8b71b726aec95c136f2"),
    ("data", 0x168000, 0x9DF40, "08507a459640f57e351ef05b7924b00f41f7c5f88f2fd4416cd457e6e59b71ef"),
]
MEMORY_SIZE = 0x52F000  # including zeroed data. The next module starts here
FIRMWARE, FIRMWARE_SIZE = 0x176A00, 583641
PAGE = 0x1000
PAIR_ID, PAIR_ID_SIZE = 0x6C, 16  # in a reserved field of both NSO headers

# address, original instruction as bytes, call (bl), jump (b) or entry (b, replaces a whole function), function in our
# module, what it does. For an entry, our module repeats the original instruction and then continues behind it.
HOOKS = [
    (0x02A68C, "99060094", "call", "hook_parse_rsn", "security details for the status text"),
    (0x02A768, "62060094", "call", "hook_parse_rsn", "security details for the protection check"),
    (0x03E7A8, "52b6ff97", "call", "hook_parse_rsn", "security details for the network choice"),
    (0x034CB0, "10ddff17", "jump", "hook_parse_rsn", "security details for everything else"),
    (0x022EB0, "fd7bbda9", "entry", "hook_receive_eapol", "key messages for the supplicant"),
    (0x017AF0, "b4000494", "call", "hook_scan_copy", "network list for nifm"),
    (0x06299C, "b5070094", "call", "hook_associate", "connect"),
    (0x0629BC, "ad070014", "jump", "hook_associate", "connect, second try"),
    (0x0665AC, "31030094", "call", "hook_before_join", "last step before the join command"),
    (0x062D80, "b0f8ff97", "call", "hook_chip_event", "events from the chip"),
    (0x0E4620, "08ecff97", "call", "hook_wake_on_wlan", "choice of sleep mode"),
    (0x062DEC, "2d220094", "call", "hook_set_mode", "a mode is opened"),
    (0x1000C4, "4f1e0094", "call", "hook_firmware_loaded", "chip firmware was written"),
]
# Only with --channels-149: local play must never be hosted on the added channels.
CHANNEL_HOOKS = [
    (0x0EFE50, "b804ff97", "call", "hook_host_frequency", "no local play hosting on 5745 MHz and above"),
]
# Only with --80mhz. wlan starts its supplicant with six options. The fifth is "-K" if a debug setting is on, and otherwise
# an empty text, where the option parser stops. So it never reads the sixth, which says that this is an OLED. This swaps them.
WIDE_CHANGES = [
    (0x0EF7A4, "e92302a9", "e82702a9", "options: the model before the empty one, so that it is read"),
]
# Only if the add-on is the diagnostic build (subsdk0-diag.elf), which has these functions.
DIAGNOSTIC_HOOKS = [
    (0x0E5C24, "87040094", "call", "hook_link_report", "command 120: report width, rate and retries"),
    (0x062DEC, "2d220094", "call", "hook_set_mode_diag", "a mode is opened"),  # goes on to hook_set_mode
]
ORIGINALS = {"hook_receive_eapol": "wlan_receive_eapol"}  # how entry hooks go on


class Refused(Exception):
    pass


def lz4_block(data, size):
    """Decompress one raw LZ4 block, from the public block format description."""
    out, at = bytearray(), 0

    def length(value):
        nonlocal at
        if value == 15:
            while True:
                value, at = value + data[at], at + 1
                if data[at - 1] != 255:
                    break
        return value

    while True:
        token, at = data[at], at + 1
        n = length(token >> 4)
        if at + n > len(data) or len(out) + n > size:
            raise Refused("damaged compressed data")
        out += data[at:at + n]
        at += n
        if at == len(data):
            break
        distance, at = data[at] | data[at + 1] << 8, at + 2
        n = length(token & 15) + 4
        start = len(out) - distance
        if distance == 0 or start < 0 or len(out) + n > size:
            raise Refused("damaged compressed data")
        if distance >= n:
            out += out[start:start + n]
        else:
            piece = bytes(out[start:])
            out += (piece * (n // distance + 1))[:n]
    if len(out) != size:
        raise Refused("damaged compressed data")
    return bytes(out)


def read_nso(raw):
    """Returns (header, [(address, bytes) for text, rodata, data], zeroed size). Checks the stored hashes."""
    if len(raw) < 0x100 or raw[:4] != b"NSO0":
        raise Refused("this is not an NSO file")
    flags = struct.unpack_from("<I", raw, 12)[0]
    if flags & ~0x3F:
        raise Refused("unknown NSO flags")
    segments = []
    for i in range(3):
        offset, address, size = struct.unpack_from("<3I", raw, 0x10 + 16 * i)
        stored = struct.unpack_from("<I", raw, 0x60 + 4 * i)[0] if flags >> i & 1 else size
        data = raw[offset:offset + stored]
        if len(data) != stored:
            raise Refused("the file is cut short")
        try:
            data = lz4_block(data, size) if flags >> i & 1 else data
        except IndexError:
            raise Refused("damaged compressed data") from None
        if flags >> (3 + i) & 1 and hashlib.sha256(data).digest() != raw[0xA0 + 32 * i:0xC0 + 32 * i]:
            raise Refused("a stored hash does not match")
        segments.append((address, data))
    return raw[:0x100], segments, struct.unpack_from("<I", raw, 0x3C)[0]


def write_nso(header, segments, zeroed, name):
    """Builds an uncompressed NSO. Fields not set here are kept from header."""
    out = bytearray(header)
    out[:4] = b"NSO0"
    struct.pack_into("<I", out, 12, 0x38)  # nothing compressed, all three hashes checked
    body = name + bytes(-len(name) % 16)
    for i, (address, data) in enumerate(segments):
        last = [0x100, len(name), zeroed][i]  # name offset, name size, zeroed data size
        struct.pack_into("<4I", out, 0x10 + 16 * i, 0x100 + len(body), address, len(data), last)
        struct.pack_into("<I", out, 0x60 + 4 * i, len(data))
        out[0xA0 + 32 * i:0xC0 + 32 * i] = hashlib.sha256(data).digest()
        body += data + bytes(-len(data) % 16)
    return bytes(out + body)


def load_driver(path):
    """Returns ([(address, bytes)] for text, rodata, data, {symbol: address})."""
    d = open(path, "rb").read()
    if d[:7] != b"\x7fELF\x02\x01\x01" or struct.unpack_from("<H", d, 18)[0] != 183:
        raise Refused(f"{path} is not a 64-bit Arm ELF file")
    phoff, shoff = struct.unpack_from("<QQ", d, 32)
    phnum, _, shnum = struct.unpack_from("<HHH", d, 56)
    segments, flags, symbols = [], [], {}
    for i in range(phnum):
        kind, flag, offset, address, _, filesz = struct.unpack_from("<IIQQQQ", d, phoff + 56 * i)
        if kind == 1:
            segments.append((address, d[offset:offset + filesz]))
            flags.append(flag)
    for i in range(shnum):
        _, kind, _, _, offset, size, link, _, _, _ = struct.unpack_from("<IIQQQQIIQQ", d, shoff + 64 * i)
        if kind in (4, 9):
            raise Refused("our module contains relocations, which nothing would apply")
        if kind == 2:
            names = struct.unpack_from("<Q", d, shoff + 64 * link + 24)[0]
            for at in range(offset, offset + size, 24):
                name, _, _, _, value = struct.unpack_from("<IBBHQ", d, at)
                symbols[d[names + name:d.index(b"\0", names + name)].decode()] = value
    if flags != [5, 4, 6]:
        raise Refused("our module must have text, rodata and data, in this order")
    return segments, symbols


def branch(site, target, link):
    offset = target - site
    if offset % 4 or not -(1 << 27) <= offset < 1 << 27:
        raise Refused(f"branch from {site:#x} to {target:#x} is out of range")
    return struct.pack("<I", (0x94000000 if link else 0x14000000) | offset >> 2 & 0x3FFFFFF)


def patch_main(segments, driver, symbols, chip_elf, channels_149=False, wide=False):
    """Returns (new segments, [(address, old, new, note)])."""
    try:
        code, chip_symbols = chip_patch.load_elf(chip_elf)
    except SystemExit as e:
        raise Refused(e) from None
    text, data = bytearray(segments[0][1]), bytearray(segments[2][1])
    changes = []
    driver_end = symbols["module_text_end"]
    hooks = HOOKS + (CHANNEL_HOOKS if channels_149 else [])
    if "hook_link_report" in symbols:
        replaced = {site for site, *_ in DIAGNOSTIC_HOOKS}
        hooks = [hook for hook in hooks if hook[0] not in replaced] + DIAGNOSTIC_HOOKS
    for site, original, new, note in WIDE_CHANGES if wide else []:
        if text[site:site + 4].hex() != original:
            raise Refused(f"unexpected instruction at {site:#x}")
        text[site:site + 4] = bytes.fromhex(new)
        changes.append((site, original, new, note))
    for site, original, kind, name, note in hooks:
        if text[site:site + 4].hex() != original:
            raise Refused(f"unexpected instruction at {site:#x}")
        target = symbols[name]
        if not MEMORY_SIZE < target < driver_end:
            raise Refused(f"{name} is outside our module")
        if kind == "entry":
            at = symbols[ORIGINALS[name]]
            if driver[0][1][at - MEMORY_SIZE:][:8] != bytes.fromhex(original) + branch(at + 4, site + 4, False):
                raise Refused(f"our module does not continue correctly at {site:#x}")
        new = branch(site, target, kind == "call")
        text[site:site + 4] = new
        changes.append((site, original, new.hex(), f"{kind} {name}: {note}"))

    at = FIRMWARE - segments[2][0]
    whole = chip_patch.patch(bytes(data[at:at + FIRMWARE_SIZE]), code, chip_symbols)
    ro_address, rodata = driver[1]
    ours = rodata[symbols["chip_code"] - ro_address:symbols["chip_code_end"] - ro_address]
    if ours != whole[FIRMWARE_SIZE:]:
        raise Refused("our module contains a different chip code. Build chip/ and then driver/ again")
    if channels_149:
        whole = channel_patch.patch(whole)  # after chip_patch, which insists on the stock image
    data[at:at + FIRMWARE_SIZE] = whole[:FIRMWARE_SIZE]
    for site, _, name, original in chip_patch.HOOKS:
        place = FIRMWARE + site - chip_patch.BASE
        new = whole[site - chip_patch.BASE:][:4].hex()
        changes.append((place, original, new, f"chip firmware {site:#x}: {name}"))
    if channels_149:
        for address, original, new, what in channel_patch.changed_bytes():
            changes.append((FIRMWARE + address - channel_patch.BASE, original, new,
                            f"chip firmware {address:#x}: channels 149-165, {what}"))
    return [(segments[0][0], bytes(text)), segments[1], (segments[2][0], bytes(data))], changes


def check_changes(old, new, changes):
    """Raises unless the listed places are the only difference. Returns the number of changed bytes."""
    allowed = {address + i for address, original, *_ in changes for i in range(len(original) // 2)}
    count = 0
    for (address, a), (address2, b) in zip(old, new):
        if address != address2 or len(a) != len(b):
            raise Refused("a segment moved or changed size")
        for page in range(0, len(a), PAGE):
            if a[page:page + PAGE] != b[page:page + PAGE]:
                for i in range(page, min(page + PAGE, len(a))):
                    if a[i] != b[i]:
                        count += 1
                        if address + i not in allowed:
                            raise Refused(f"unlisted change at {address + i:#x}")
    return count


def build_driver(driver, symbols, pair_id):
    base = symbols["module_text"]
    if base != MEMORY_SIZE:
        raise Refused("our module was linked for a different wlan")
    segments = [(address - base, data) for address, data in driver]
    if any(address % PAGE for address, _ in segments):
        raise Refused("our module's segments are not page aligned")
    header = bytearray(0x100)
    header[PAIR_ID:PAIR_ID + PAIR_ID_SIZE] = pair_id
    header[0x40:0x54] = hashlib.sha256(b"".join(data for _, data in segments)).digest()[:20]
    ro = symbols["module_rodata"]  # where the (empty) export tables are, relative to rodata
    struct.pack_into("<6I", header, 0x88, 0, 0, symbols["module_dynstr"] - ro, 1, symbols["module_dynsym"] - ro, 24)
    return write_nso(header, segments, symbols["module_bss_end"] - symbols["module_data_end"], b"\0")


def run(main_path, driver_path, chip_path, say=print, channels_149=False, wide=False):
    """Returns {"main": bytes, "subsdk0": bytes}. Raises Refused or ValueError if anything is not as expected."""
    raw = open(main_path, "rb").read()
    header, segments, zeroed = read_nso(raw)
    if header[0x40:0x60].hex() != MODULE_ID + "00" * 12:
        raise Refused("this is not wlan from system version 20.3.0")
    for (address, data), (name, want_address, size, digest) in zip(segments, SEGMENTS):
        if (address, len(data)) != (want_address, size) or hashlib.sha256(data).hexdigest() != digest:
            raise Refused(f"the {name} segment is not the known one")
    if segments[2][0] + len(segments[2][1]) + zeroed != MEMORY_SIZE:
        raise Refused("unexpected memory size")
    name_at, name_size = struct.unpack_from("<I", raw, 0x1C)[0], struct.unpack_from("<I", raw, 0x2C)[0]

    driver, symbols = load_driver(driver_path)
    new, changes = patch_main(segments, driver, symbols, chip_path, channels_149, wide)
    # The hooks in main lead to fixed places in one build of subsdk0. The same id in both lets the loader see a mix.
    pair_id = hashlib.sha256(b"".join(data for _, data in new + driver)).digest()[:PAIR_ID_SIZE]
    header = bytearray(header)
    header[PAIR_ID:PAIR_ID + PAIR_ID_SIZE] = pair_id
    main = write_nso(header, new, zeroed, raw[name_at:name_at + name_size])
    subsdk0 = build_driver(driver, symbols, pair_id)

    # Read our own output back, as the console would.
    header2, back, zeroed2 = read_nso(main)
    if header2[0x40:0x60] != header[0x40:0x60] or zeroed2 != zeroed:
        raise Refused("the output header is wrong")
    count = check_changes(segments, back, changes)
    header3, ours, _ = read_nso(subsdk0)
    if not header2[PAIR_ID:PAIR_ID + PAIR_ID_SIZE] == header3[PAIR_ID:PAIR_ID + PAIR_ID_SIZE] == pair_id:
        raise Refused("the output pair id is wrong")
    if [data for _, data in ours] != [data for _, data in driver]:
        raise Refused("the output subsdk0 is wrong")
    for address, old, now, note in changes:
        say(f"{address:#08x}  {old} -> {now}  {note}")
    say(f"{len(changes)} places changed, {count} bytes. Nothing else in main changed.")
    if wide:
        say("Option --80mhz is ON: an OLED can use 5 GHz channels up to 80 MHz wide. Other models stay at 20 MHz.")
    if channels_149:
        say("Option --channels-149 is ON: a U1 console can use 5 GHz channels 149-165 at up to 7.5 dBm, but not host "
            "local play there.\nNintendo does not declare these channels for the EU OLED. Using them is your own "
            "responsibility and local rules apply.")
    return {"main": main, "subsdk0": subsdk0}


def write_files(folder, files):
    """Writes all files or none. Each gets its name only when all are complete."""
    os.makedirs(folder, exist_ok=True)
    made = []
    try:
        for name, data in files.items():
            temporary = os.path.join(folder, f"{name}.{os.getpid()}.tmp")
            with open(temporary, "xb") as f:
                made.append(temporary)
                f.write(data)
        for i, name in enumerate(files):
            path = os.path.join(folder, name)
            if os.path.lexists(path):  # never overwrite. Windows would refuse the rename, others would not
                raise Refused(f"{name} already exists in {folder}")
            os.rename(made[i], path)
            made[i] = path
    except BaseException:
        for path in made:
            os.remove(path)
        raise


def main():
    args = sys.argv[1:]
    channels_149 = "--channels-149" in args
    wide = "--80mhz" in args
    args = [a for a in args if a not in ("--channels-149", "--80mhz")]
    if len(args) not in (3, 4) or any(a.startswith("--") for a in args):
        sys.exit(__doc__)
    folder = args[2]
    default = "wpa3-diag.elf" if args[1].endswith("-diag.elf") else \
              "wpa3-rom.elf" if args[1].endswith("-rom.elf") else "wpa3.elf"
    chip = args[3] if len(args) == 4 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chip",
                                                       "build", default)
    try:
        for name in ("main", "subsdk0"):
            if os.path.lexists(os.path.join(folder, name)):
                raise Refused(f"{name} already exists in {folder}")
        files = run(args[0], args[1], chip, channels_149=channels_149, wide=wide)
        write_files(folder, files)
        for name, data in files.items():
            print(f"{name}: {len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}")
    except (Refused, ValueError, KeyError, OSError) as e:
        sys.exit(f"Not patched: {e}")
    except (struct.error, IndexError, OverflowError) as e:  # what reading a cut or damaged ELF ends in
        sys.exit(f"Not patched: an input file is damaged ({e})")


if __name__ == "__main__":
    main()
