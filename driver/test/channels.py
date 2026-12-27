# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""The chip firmware's own regulatory (CLM) functions in an Arm emulator, before and after channel_patch.

The CLM library is inside the firmware image and runs unmodified here. None of the calls below reach the chip ROM: any
ROM call stops the test. What the ROM's channel code does with these results (radar and passive flags, joining) is not
covered. The firmware comes from the user's own wlan file and is never part of the repository.
"""
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import *

BASE, SCRATCH, STOP, STACK = 0x180000, 0x300000, 0x400000, 0x4FF000
# Functions and data of firmware 7.35.252.108
HEADER, CLM_INIT, LOOKUP, LOOKUP_8BIT, DEF, CHANNELS, FLAGS, LIMITS, REG_LIMIT, HT_MAPS, REGISTRY = (
    0x1DBCCC, 0x1AD598, 0x1AE1F2, 0x1AD6B2, 0x1AD718, 0x1AD7CC, 0x1AD860, 0x1ADB00, 0x1AE000, 0x1ADE98, 0x1DB830)
REGS = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]
BW = {20: 0, 40: 1, 80: 2}
# Subchannel numbers of clm_limits: the whole channel, then every narrower part of it.
SUB = {20: [0], 40: range(0, 3), 80: range(0, 7)}
GRID = {20: [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144,
             149, 153, 157, 161, 165, 169, 173, 177],
        40: [38, 46, 54, 62, 102, 110, 118, 126, 134, 142, 151, 159, 167, 175],
        80: [42, 58, 106, 122, 138, 155, 171]}
NEW20, EU20 = [149, 153, 157, 161, 165], [36, 40, 44, 48, 52, 56, 60, 64] + list(range(100, 141, 4))


class Clm:
    def __init__(self, image):
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(0, 0x100000)
        uc.mem_map(BASE, 0x100000)
        uc.mem_map(SCRATCH, 0x200000)
        uc.mem_write(BASE, image)
        uc.mem_write(0x84530, b"CLM DATA\0")  # the ROM string clm_init compares against

        def rom(uc, at, size, _):
            raise AssertionError(f"unexpected ROM call {at:#x} from {uc.reg_read(UC_ARM_REG_LR):#x}")
        uc.hook_add(UC_HOOK_CODE, rom, begin=0, end=0xFFFFF)
        self.next = SCRATCH
        assert self.call(CLM_INIT, HEADER) == 0, "clm_init failed"

    def put(self, data):
        at, self.next = self.next, self.next + (len(data) + 15 & ~15)
        self.uc.mem_write(at, bytes(data))
        return at

    def read(self, at, n):
        return bytes(self.uc.mem_read(at, n))

    def u32(self, at):
        return struct.unpack("<I", self.read(at, 4))[0]

    def call(self, fn, *args):
        uc = self.uc
        for reg, value in zip(REGS, args):
            uc.reg_write(reg, value & 0xFFFFFFFF)
        for i, value in enumerate(args[4:]):
            uc.mem_write(STACK + 4 * i, struct.pack("<I", value & 0xFFFFFFFF))
        uc.reg_write(UC_ARM_REG_SP, STACK)
        uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        uc.emu_start(fn | 1, STOP, count=2_000_000)
        assert uc.reg_read(UC_ARM_REG_PC) == STOP, "did not return"
        return struct.unpack("<i", struct.pack("<I", uc.reg_read(UC_ARM_REG_R0)))[0]

    # ---- the CLM interface, as the ROM uses it
    def lookup(self, name, rev):
        """Country and 16-bit revision (as wlan passes them) -> (result, built-in index)."""
        out = self.put(bytes(4))
        result = self.call(LOOKUP, self.put(name.encode() + b"\0\0"), rev, out)
        return result, self.u32(out)

    def locales(self, index):
        out = self.put(bytes(0x14))
        assert self.call(DEF, index, out) == 0
        return out

    def bits(self, at):
        data = self.read(at, 25)
        return [n for n in range(200) if data[n >> 3] >> (n & 7) & 1]

    def channels(self, loc):
        valid, restricted = self.put(bytes(25)), self.put(bytes(25))
        assert self.call(CHANNELS, loc, 1, valid, restricted) == 0
        return self.bits(valid), self.bits(restricted)

    def flags(self, loc):
        out = self.put(bytes(4))
        assert self.call(FLAGS, loc, 1, out) == 0
        return self.u32(out)

    def ht_channels(self, loc):
        a, b = self.put(bytes(25)), self.put(bytes(25))
        assert self.call(HT_MAPS, loc, a, b) == 0
        return self.bits(a), self.bits(b)

    def regulatory(self, loc, channel):
        out = self.put(bytes(4))
        return self.u32(out) if self.call(REG_LIMIT, loc, 1, channel, out) == 0 else None

    def limits(self, loc, channel, bw, sub=0):
        """{rate index: quarter dBm} for the rates that are allowed at all. channel is the centre channel."""
        params = self.put(struct.pack("<iiii", BW[bw], 127, 2, 0))  # bandwidth, SAR off, 3 chains
        out = self.put(bytes(178))
        if self.call(LIMITS, loc, 1, channel, 0, sub, params, out) != 0:
            return {}
        return {i: v for i, v in enumerate(struct.unpack("<178b", self.read(out, 178))) if v != -128}


def snapshot(clm, countries):
    """What each factory code gets. countries: {code: (abbreviation, revision)} as wlan sends them."""
    out = {}
    for code, (name, rev) in countries.items():
        clm.next = SCRATCH
        result, index = clm.lookup(name, rev)
        assert result == 0, f"{code}: {name}/{rev} not found"
        assert (result, index) == clm.lookup(name, 1), f"{code}: not the built-in profile {name}/1"
        loc = clm.locales(index)
        valid, restricted = clm.channels(loc)
        out[code] = dict(
            locales=[clm.u32(loc + 4 * i) for i in range(4)], tail=clm.read(loc + 16, 2),
            valid=valid, restricted=restricted, flags=clm.flags(loc), ht=clm.ht_channels(loc),
            regulatory={c: clm.regulatory(loc, c) for c in GRID[20]},
            limits={(bw, c, sub): clm.limits(loc, c, bw, sub)
                    for bw, chans in GRID.items() for c in chans for sub in SUB[bw]})
    return out


def every_profile(clm):
    """Channels and limits of every profile the firmware holds."""
    out = {}
    registry = clm.u32(REGISTRY + 40)
    table = clm.u32(registry + 4)
    for i in range(clm.u32(registry)):
        name, rev = clm.read(table + 9 * i, 2).decode("latin1"), clm.read(table + 9 * i + 2, 1)[0]
        clm.next = SCRATCH
        index = clm.put(bytes(4))
        assert clm.call(LOOKUP_8BIT, clm.put(name.encode() + b"\0\0"), rev, index) == 0, name
        loc = clm.locales(clm.u32(index))
        out[f"{name}/{rev}"] = (clm.channels(loc), clm.flags(loc), clm.ht_channels(loc),
                                [clm.limits(loc, c, 20) for c in GRID[20]],
                                [clm.limits(loc, c, 80) for c in GRID[80]])
    return out


def check(stock, patched, countries):
    """Raises unless the patched image adds 149-165 at 7.5 dBm to U1 and changes nothing else that matters."""
    old, new = Clm(stock), Clm(patched)
    before, after = snapshot(old, countries), snapshot(new, countries)
    b, a = before["U1"], after["U1"]
    assert b["valid"] == EU20, b["valid"]
    assert all(v == 30 for t in b["limits"].values() for v in t.values()), "stock U1 is not 7.5 dBm everywhere"
    assert a["valid"] == EU20 + NEW20, a["valid"]
    assert a["restricted"] == b["restricted"] == [] and a["flags"] == b["flags"] and a["tail"] == b["tail"]
    assert all(v <= 30 for t in a["limits"].values() for v in t.values()), "a limit above 7.5 dBm"
    assert all(a["regulatory"][c] == 30 for c in a["valid"])
    assert all(a["limits"][k].items() >= v.items() for k, v in b["limits"].items()), "a stock limit changed"
    assert all(a["regulatory"][c] == v for c, v in b["regulatory"].items() if v is not None)
    for c in NEW20:
        assert a["limits"][20, c, 0].keys() == a["limits"][20, 36, 0].keys(), f"rates of channel {c}"
        assert max(a["limits"][20, c, 0].values()) == 30, c
    for bw, centre, like in ((40, 151, 38), (40, 159, 38), (80, 155, 42)):
        for s in SUB[bw]:
            assert a["limits"][bw, centre, s], (bw, centre, s)
            assert a["limits"][bw, centre, s].keys() == a["limits"][bw, like, s].keys(), (bw, centre, s)
    # The HT maps follow the limit ranges, so they also name 144 and 169-177. Those stay invalid channels.
    added = set(a["ht"][0]) - set(b["ht"][0])
    assert set(NEW20) <= added and set(b["ht"][0]) <= set(a["ht"][0])
    assert not (added - set(NEW20)) & set(a["valid"])
    for code in countries:
        assert code == "U1" or before[code] == after[code], f"{code} changed"

    x, y = every_profile(old), every_profile(new)
    changed = sorted(k for k in x if x[k] != y[k])
    assert changed == ["JP/1", "US/0"], changed
    # US/0 shares the channel set. No wlan table entry selects it, and it only loses channels.
    assert set(y["US/0"][0][0]) < set(x["US/0"][0][0])
