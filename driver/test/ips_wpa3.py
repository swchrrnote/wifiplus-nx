#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests the IPS file of tools/wpa3_ips.py: applied as Atmosphere does, then wlan's own code runs in an emulator.

  py -3.12 driver/test/ips_wpa3.py main

"main" is the file from your own console's wlan ExeFS, of HOS 20.3.0 or 23.6.0. chip/ and driver/ must be built. These are
the tests of emulate.py for the loader build, except those about subsdk0 itself. Tests with channels 149-165 use both IPS
files at once. Nothing is written.
"""
import struct, sys
from pathlib import Path

import emulate
import ips
import places
from wlan import BASE, Wlan, wlan_patch

import channel_patch, chip_patch, ips_patch, wpa3_ips

ROOT = Path(__file__).parents[2]
CHIP_ELF = str(ROOT / "chip" / "build" / "wpa3.elf")


class Tests(emulate.Tests):
    def __init__(self, raw):
        self.raw, self.chip_elf, self.deepest = raw, CHIP_ELF, {}
        self.known, self.listed, self.file = wpa3_ips.run(raw)
        channels = ips_patch.build(ips_patch.check(raw))
        self.driver_elf = str(ROOT / "driver" / "build" / f"ips-{self.known.hos}.elf")
        self.driver, self.symbols = wlan_patch.load_driver(self.driver_elf)
        self.before, self.after, self.patched = ips.apply(raw, self.file)
        # The original, in the same form. An IPS file without entries changes nothing.
        self.original = ips.apply(raw, b"PATCHEOF")[2]
        one, _, both = ips.apply(raw, self.file[:-3] + channels[5:])
        other = ips.apply(raw, channels[:-3] + self.file[5:])[2]
        assert both == other, "the order of the two IPS files matters"
        self.on, self.subsdk0 = (both, None), None
        self.firmware = self.before[self.known.firmware:self.known.firmware + wlan_patch.FIRMWARE_SIZE]

    def our_code(self):
        return self.driver[0]

    def our_memory(self, w):
        return w.r(BASE + self.symbols["free_bss"], w.v.size - self.symbols["free_bss"])

    def changed(self, address, data, old=None):
        return dict(patched=self.change(self.patched, address, data, old))

    def only_listed(self):
        """Exactly the listed places differ, the code is where nothing else is, and the variables start as zeroes."""
        differ = {i for i in range(len(self.before)) if self.before[i] != self.after[i]}
        listed = {at + i for at, _, new, _ in self.listed for i in range(len(new))}
        assert differ <= listed and len(self.listed) == 14 + 2 + len(chip_patch.HOOKS), len(self.listed)
        for at, old, new, _ in self.listed:
            assert self.before[at:at + len(old)] == old and self.after[at:at + len(new)] == new
        begin, end = self.symbols["module_bss"], self.symbols["module_bss_end"]
        v = places.VERSIONS[self.known.module]
        mod = struct.unpack_from("<I", self.before, 4)[0]
        zeroed_end = mod + struct.unpack_from("<i", self.before, mod + 12)[0]  # as wlan's own header has it
        assert zeroed_end <= begin < end <= v.size == len(self.before) and not any(self.after[begin:end])
        # The unwind table keeps its first entry, which all others refer to, and its end mark.
        table = mod + struct.unpack_from("<i", self.before, mod + 20)[0]
        assert table < self.driver[1][0] and self.driver[1][0] + len(self.driver[1][1]) <= self.symbols["free_rodata_end"]

    def tool_refuses(self):
        header, segments, zeroed = wlan_patch.read_nso(self.raw)
        for segment, at in ((0, 0x100), (0, self.listed[0][0]), (1, 0x40), (2, 0x9000)):
            bad = [(a, bytearray(d)) for a, d in segments]
            bad[segment][1][at] ^= 1
            self.refused(wlan_patch.write_nso(header, bad, zeroed, b""))
        unknown = bytearray(self.raw)
        unknown[0x40] ^= 1
        self.refused(bytes(unknown))
        self.refused(self.raw[:0x5000])
        other = {"20.3.0": "23.6.0", "23.6.0": "20.3.0"}[self.known.hos]
        self.refused(self.raw, self.driver_elf.replace(self.known.hos, other))
        self.refused(self.raw, self.driver_elf, CHIP_ELF.replace("wpa3.elf", "wpa3-diag.elf"))

    @staticmethod
    def refused(*args):
        try:
            wpa3_ips.run(*args)
        except (wlan_patch.Refused, ValueError):
            return
        raise AssertionError("accepted")

    def start_up(self):
        w, s = Wlan(self.patched), Wlan(self.original)
        assert w.modules == s.modules == [0]
        _, segments, _ = wlan_patch.read_nso(self.original)
        at, size = segments[2][0], len(segments[2][1])
        a, b = bytearray(w.r(BASE + at, size)), s.r(BASE + at, size)
        for site, *_ in chip_patch.HOOKS:
            i = self.known.firmware - at + site - chip_patch.BASE
            a[i:i + 4] = b[i:i + 4]
        assert bytes(a) == b

    def bss_command(self):
        """The supplicant's own command handler: "BSS" fails, others answer as before."""
        w, s = Wlan(self.patched), Wlan(self.original)
        for x in (w, s):
            x.objects()
        reached = []
        s.stub(0x5AC00, lambda: reached.append(1))  # the function whose place our code takes
        for command, same in ((b"BSS 0", False), (b"BSS FIRST", False), (b"PING", True), (b"nonsense", True),
                              (b"BSS_FLUSH 0", True), (b"BSS_EXPIRE_AGE 200", True)):
            answers = []
            for x in (w, s):
                size = x.alloc(8)
                at = x.call(0x55700, x.wpa_s, x.put(command + b"\0"), size)
                answers.append(x.r(at, x.r64(size)))
            assert (answers[0] == answers[1]) == same, (command, answers)
            assert same or answers[0] == b"FAIL\n", (command, answers)
            assert len(reached) == (not same), "only this command leads to that function"
            reached.clear()

    def channels_patch(self):
        """Both IPS files together change what each of them changes, and nothing else."""
        both = wlan_patch.read_nso(self.on[0])[1]
        channels = wlan_patch.read_nso(ips.apply(self.raw, ips_patch.build(ips_patch.check(self.raw)))[2])[1]
        plain, ours = (wlan_patch.read_nso(x)[1] for x in (self.original, self.patched))
        for segment in range(3):
            for i, (p, a, b, c) in enumerate(zip(*(x[segment][1] for x in (plain, ours, channels, both)))):
                assert p == a == b == c or (c == a != p == b) or (c == b != p == a), (segment, i)

    WITHOUT = ("patch_tool", "pair_id", "patch_files", "channels_off")
    # These call further functions that were not looked up in 23.6.0. test/ips.py covers hosting there.
    ONLY_20_3_0 = ("channels_host", "channels_host_caller", "channels_join_scan", "channels_profiles")

    @property
    def LIST(self):
        out = [("Only the listed bytes differ", "only_listed"), ("The tool refuses other files", "tool_refuses"),
               ('The command "BSS" fails, others as before', "bss_command")]
        for title, name in emulate.Tests.LIST:
            if name not in self.WITHOUT and (self.known.hos == "20.3.0" or name not in self.ONLY_20_3_0):
                title = {"start_up": "Start-up: only wlan itself, relocated as in the original",
                         "channels_patch": "Both IPS files together, in any order"}.get(name, title)
                out.append((title, name))
        return out


def build(path):
    return Tests(Path(path).read_bytes())


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print("     wlan of HOS", build(sys.argv[1]).known.hos)
    failed = emulate.run_all(build, (sys.argv[1],))
    sys.exit(f"{failed} failed" if failed else 0)


if __name__ == "__main__":
    main()
