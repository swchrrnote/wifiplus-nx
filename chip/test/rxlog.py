#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests the diagnostic record of protected management frames (rxlog.c, without a WPA3 key) with the firmware's own receive code.

  py -3.12 chip/test/rxlog.py firmware.bin chip/build/wpa3-diag.elf

Frames go into the real receive function (0x19cff8), which branches to the management function 0x19a58c. The same
frames run with and without our branch at 0x19d180. The chip's ROM is replaced as in emulate.py.
"""
import struct, sys

from emulate import AP, OWN, REGS, SAVED, Chip, chip_patch
from unicorn import UC_HOOK_CODE, UcError
from unicorn.arm_const import *

SITE, RECEIVE, MANAGEMENT, RXOFF = 0x19D180, 0x19CFF8, 0x19A58C, 36
RECORD, SIZE = 380, 32 + 380
ENTRY = REGS + SAVED + [UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR]


def ba(data, at):
    return struct.unpack_from("<I", data, 32 + at)


def entry(data, at):
    """struct rxlog_ba: (time, the filled part of the content)."""
    time, length, body, unused = struct.unpack_from("<IB9sH", data, 32 + at)
    assert length <= 9 and body[length:] == bytes(9 - length) and unused == 0
    return time, body[:length]


class Receiving(Chip):
    def stub(self, address, fn):
        if address & ~1 != RECEIVE:  # emulate.py replaces the receive function; here it is what runs
            super().stub(address, fn)


class Receiver:
    def __init__(self, firmware, elf, patched):
        self.c = c = Receiving(firmware, elf)
        if not patched:
            c.uc.mem_write(SITE, firmware[SITE - chip_patch.BASE:][:4])
        c.stub(0x3CD4, lambda: 0)  # ROM: "is this address empty?"
        c.start()
        self.counters = c.alloc(0x400)
        c.w32(c.pub + 0x88, self.counters)
        c.w32(c.wlc + 0x688, c.alloc(0x100))
        c.w32(c.wlc + 0x5F0, RXOFF)
        self.entries = []
        c.uc.hook_add(UC_HOOK_CODE, self.entered, begin=MANAGEMENT, end=MANAGEMENT)

    def entered(self, uc, at, size, _):
        sp = uc.reg_read(UC_ARM_REG_SP)
        self.entries.append(([uc.reg_read(r) for r in ENTRY], bytes(uc.mem_read(sp, 0x100))))

    def receive(self, fc, body, status1=8, ra=OWN, split=0, htc=b"", direct=False):
        """Returns the status, the frame with PLCP and FCS, and what each counter went up by."""
        c = self.c
        status = bytearray(RXOFF)
        struct.pack_into("<HH", status, 0, 100, 0)
        struct.pack_into("<H", status, 16, status1)
        status[20:24] = b"\x21\x43\x2a\xe0"  # time and channel
        frame = bytes(6) + struct.pack("<HH", fc, 0) + ra + AP + AP + b"\x10\x00" + htc + body + b"\xF0" * 4
        pkt = c.packet(bytes(status) + frame)
        if split:
            c.uc.mem_write(pkt + 14, struct.pack("<H", 0x2000))
            c.uc.mem_write(pkt + 80, struct.pack("<H", split))
        if direct:  # only our own function: the firmware first fetches the rest of such a frame from the host
            c.w32(pkt + 8, c.r32(pkt + 8) + RXOFF)
            c.uc.mem_write(pkt + 12, struct.pack("<H", len(frame)))
            c.call("pmf_receive", c.wlc, 0, c.put(status), pkt)
            return
        before = struct.unpack("<256I", c.r(self.counters, 0x400))
        try:
            c.call(RECEIVE, c.wlc, pkt)
        except UcError:
            # Past our branch, the firmware needs association state that this test doesn't have (group frames).
            print("     the firmware's own function stopped at a missing structure after its entry")
        after = struct.unpack("<256I", c.r(self.counters, 0x400))
        return bytes(status), frame, {4 * i: b - a for i, (a, b) in enumerate(zip(before, after)) if a != b}

    def record(self):
        rc, data = self.c.iovar(0, bytes(SIZE))
        assert rc == 0
        magic, version, size, undec, join, total, *rest = struct.unpack_from("<IHH3I16HI", data, 32)
        assert (magic, version, size) == (0x314C5852, 3, RECORD)
        sub, actions = rest[:16], rest[16]
        samples = [struct.unpack_from("<24sHH14sBB", data, 32 + 56 + 44 * i) for i in range(4)]
        return dict(undec=undec, join=join, total=total, sub=sub, actions=actions, samples=samples, raw=data[32:],
                    result=list(struct.unpack_from("<4I", data, 32 + 232)), block_acks=ba(data, 248)[0],
                    first=[entry(data, 252 + 16 * i) for i in range(4)], last=[entry(data, 316 + 16 * i) for i in range(4)])


CCMP = bytes.fromhex("0100002000000000")
ADDBA = bytes([3, 0, 7, 2, 0x10, 0, 0x99, 0x98, 0x97, 0x96, 0x95])
CIPHER = bytes(range(0xC0, 0xE0))
FRAMES = [  # name, frame control, body, options
    ("protected action, decrypted", 0x40D0, CCMP + ADDBA, {}),
    ("protected action, encrypted", 0x40D0, CCMP + CIPHER, {"status1": 0}),
    ("protected deauth", 0x40C0, CCMP + CIPHER, {}),
    ("protected disassoc", 0x40A0, CCMP + CIPHER, {}),
    ("protected group action", 0x40D0, CCMP + CIPHER, {"ra": b"\xff" * 6}),
    ("protected action, HT control", 0xC0D0, CCMP + ADDBA, {"htc": b"\x55" * 4}),
    ("protected action, short", 0x40D0, b"\x01\x02", {}),
    ("protected action, fifth", 0x40D0, CCMP + ADDBA, {}),
    ("protected authentication", 0x40B0, CCMP + CIPHER, {}),
    ("action", 0x00D0, ADDBA, {}),
    ("deauth", 0x00C0, b"\x07\x00", {}),
    ("authentication", 0x00B0, bytes(6), {}),
    ("beacon", 0x0080, bytes(20), {}),
    ("probe response", 0x0050, bytes(20), {}),
    ("control (block ack request)", 0x0084, bytes(8), {}),
]


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    firmware = open(sys.argv[1], "rb").read()
    stock, ours = (Receiver(firmware, sys.argv[2], patched) for patched in (False, True))
    assert ours.c.r(SITE, 4) != stock.c.r(SITE, 4) == firmware[SITE - chip_patch.BASE:][:4]
    ours.c.low = stock.c.low = 0x5FF000
    total_dropped = 0
    for name, fc, body, options in FRAMES:
        a, b = stock.receive(fc, body, **options), ours.receive(fc, body, **options)
        assert len(stock.entries) == len(ours.entries) == 1, (name, len(stock.entries), len(ours.entries))
        assert stock.entries.pop() == ours.entries.pop(), name + ": the original got different registers or stack"
        assert a[2] == b[2], (name, a[2], b[2])
        # Action frames get as far as the protected check here. Deauth and disassoc are filtered earlier, as there is no
        # association in this test.
        if fc & 0xFC == 0xD0 and options.get("ra", OWN) == OWN:
            assert b[2].get(0x1DC, 0) == (1 if fc & 0x4000 and len(body) > 7 else 0), (name, b[2])
        total_dropped += b[2].get(0x1DC, 0)
        print("ok  ", name, "-> same entry to 0x19a58c, counters", {hex(k): v for k, v in b[2].items()})

    ours.receive(0x40D0, CCMP + ADDBA[:3], split=100, direct=True)
    r = ours.record()
    assert r["total"] == 9 and r["actions"] == 6 and r["undec"] == total_dropped and r["join"] == 0, r
    assert r["result"] == [0, 0, 0, r["total"]], "without a key nothing is handled"
    assert r["sub"] == [0] * 10 + [1, 0, 1, 7, 0, 0], r["sub"]
    status, length, more, got, captured, htc = r["samples"][0]
    assert (length, more, captured, htc) == (6 + 24 + 8 + len(ADDBA) + 4, 0, 10, 0) and got == CCMP + ADDBA[:2] + bytes(4)
    assert struct.unpack_from("<H", status, 16)[0] == 8 and status[20:24] == b"\x21\x43\x2a\xe0"
    assert r["samples"][1][3] == CCMP + CIPHER[:2] + bytes(4)
    assert r["samples"][2][3] == CCMP + ADDBA[:2] + bytes(4) and r["samples"][2][5] == 1, "HT control"
    assert r["samples"][3][3][:6] == b"\x01\x02" + b"\xF0" * 4, "short"
    assert OWN not in r["raw"] and AP not in r["raw"] and b"\x99\x98" not in r["raw"], "address or payload kept"
    assert r["block_acks"] == 0 and r["raw"][248:] == bytes(RECORD - 248), "nothing was decrypted here"
    print("ok   Record: counts, the first four unicast action frames, no address, no payload beyond category and action")

    c = ours.c
    assert c.iovar(0, bytes(32)) == stock.c.iovar(0, bytes(32)), "the status alone is as before"
    assert c.iovar(0, bytes(SIZE - 1))[1][32:] == bytes(SIZE - 33)
    assert c.configure(op=0) == 0 and ours.record()["total"] == 9, "clear keeps the record"
    assert c.configure(password=b"correct horse battery") == 0
    r = ours.record()
    assert (r["total"], r["actions"], r["join"], r["undec"]) == (0, 0, total_dropped, total_dropped) and r["samples"][0][1] == 0
    print("ok   Record: kept after clear, zeroed when a new WPA3 connection is configured")
    ours.receive(0x40D0, b"\x20\x21\x22")
    r = ours.record()
    assert r["actions"] == 1 and r["samples"][0][3:5] == (b"\x20\x21\x22" + b"\xF0" * 4 + bytes(7), 7)
    print("ok   A short frame is read only up to its end")
    print(f"deepest stack use {0x5FF000 - stock.c.low} bytes without our branch, {0x5FF000 - ours.c.low} with it")


if __name__ == "__main__":
    main()
