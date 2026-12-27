#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests that our own management frames go out encrypted on WPA3 (pmf.c), with the chip's real ROM.

  py -3.12 chip/test/pmf_tx.py firmware.bin rom.bin chip/build/wpa3.elf     (also wpa3-diag.elf)

"rom.bin" is the copy that the ROM reader build makes on your own console (docs/components/probe.md). The WPA3 login runs
as in emulate.py. Then the real ROM replaces the simple versions of its functions, and the ROM and the firmware build and
queue frames by themselves. Only packet memory, the station lookup and the queue behind it are simple versions. The
result is compared with the CCMP code in pmf.py, which is checked against the example in IEEE 802.11.
"""
import os, struct, sys

from emulate import AP, OWN, RSN_WPA2, Chip, chip_patch, four_way, sae
from pmf import PASSWORD, RSN_WPA3, check_reference, frame
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

GET_MGMT, QUEUE_MGMT, SEND_DELBA, SITE = 0x25AD4, 0x29F54, 0x33EE0, 0x1977D4
WSEC, WPA_AUTH, FLAGS, KEY, ON, MARKED = 80, 90, 8, 12, 0x200, 0x20000000


class RealChip(Chip):
    real = False

    def stub(self, address, fn):
        address &= ~1
        count = fn.__code__.co_argcount

        def run(uc, at, size, _):
            if not self.real:
                result = fn(*[self.arg(i) for i in range(count)])
                uc.reg_write(UC_ARM_REG_R0, (result or 0) & 0xFFFFFFFF)
        self.uc.mem_write(address, b"\x70\x47")
        self.uc.hook_add(UC_HOOK_CODE, run, begin=address, end=address)

    def go_real(self, rom, patched):
        """From here on the ROM is the real one, and so is every firmware function that had a simple version."""
        c, uc = self, self.uc
        self.real = True
        uc.mem_write(0, rom)
        base, end = chip_patch.BASE, chip_patch.PAYLOAD
        self.queued, self.packets, self.freed_packets = [], 0, []
        # The firmware's data was written to only by our code, which is behind the image. Put its code back.
        for at in range(base, end, 0x1000):
            n = min(0x1000, end - at)
            uc.mem_write(at, self.image[at - base:][:n])
        if not patched:
            uc.mem_write(SITE, bytes.fromhex("82f6c4fd"))
        uc.ctl_remove_cache(0, 0xA0000)
        uc.ctl_remove_cache(base, end)

        def pktget(osh, n):
            at, buf = c.alloc(96), c.alloc(n + 64)
            uc.mem_write(at, bytes(96))
            uc.mem_write(buf, b"\x5A" * (n + 64))
            uc.mem_write(at + 8, struct.pack("<IHH", buf + 32, n, 0))
            self.limits = (buf + 32, buf + 32 + n)
            return at

        def find(wlc, cfg, ea):
            return c.scb if c.r(ea, 6) == AP else 0

        def header(wlc, pkt):
            self.queued.append((c.packet_data(pkt), c.r32(pkt + 24), c.r32(pkt + 40)))
        Chip.stub(c, 0x89A3C, pktget)
        Chip.stub(c, 0x6BC68, find)
        Chip.stub(c, 0x1A360, header)          # stores the queue options before the frame
        Chip.stub(c, 0x18F110, lambda: 1)      # into the queue: done
        Chip.stub(c, 0x19508E, lambda: 0)      # start sending
        Chip.stub(c, 0x18A838, lambda osh, pkt: self.freed_packets.append(pkt))

    # ---- what the firmware does
    def send(self, fc, body, to=AP):
        """wlc_frame_get_mgmt and wlc_sendmgmt, both the real ROM."""
        c, where = self, self.alloc(16)
        bssid, own, da = c.put(AP), c.cfg + 0xDE, c.put(to)
        self.queued.clear(), self.freed_packets.clear()
        # The category matters when the room is made: 0x25ad4 passes none (0), 0x25a74 passes it as its last argument.
        pkt = c.call(GET_MGMT, c.wlc, fc, da, own, bssid, len(body), where)
        assert pkt
        c.uc.mem_write(c.r32(where), body)
        self.before = c.packet_data(pkt)
        c.call(QUEUE_MGMT, c.wlc, pkt, c.r32(c.wlc + 0x5CC), c.scb)
        return pkt


def connect(firmware, rom, elf, akm=8, patched=True, wsec=None):
    c = RealChip(firmware, elf)
    c.start()
    c.w32(c.pub + 0x88, c.alloc(0x400))
    c.w32(c.wlc + 0x68C, c.sym["switch_a3_mfp_ctx"])
    c.uc.mem_write(c.pub + 0x4E, b"\1")
    # The key as wlc_key_insert leaves it: AES-CCM (4), 8 bytes in front, 8 behind.
    c.key = c.alloc(256)
    # The driver sets AES (4), then "mfp" = 2 adds 0x600. A later "wsec" from the host would take that away again.
    c.w32(c.cfg + WSEC, (0x604 if akm == 8 else 4) if wsec is None else wsec)
    assert c.configure(akm=akm, password=PASSWORD) == 0
    if akm == 8:
        ap = four_way(c, 8, sae(c, PASSWORD).pmk, RSN_WPA3)
    else:
        import hashlib
        ap = four_way(c, 2, hashlib.pbkdf2_hmac("sha1", PASSWORD, b"TestNetwork", 4096, 32), RSN_WPA2)
    assert ap
    c.uc.mem_write(c.key + 6, bytes([4, 0, 4]))
    c.uc.mem_write(c.key + 14, b"\x08\x08" + struct.pack("<I", 16) + ap.tk)
    c.w32(c.scb + KEY, c.key)
    c.uc.mem_write(c.cfg + WPA_AUTH, struct.pack("<H", 0x80))
    c.uc.mem_write(c.cfg + 6, b"\0")
    c.uc.mem_write(c.cfg + 216, AP)
    networks = c.alloc(32)  # the firmware's list of its networks, with this one only
    c.uc.mem_write(networks, struct.pack("<8I", c.cfg, *[0] * 7))
    c.w32(c.wlc + 0x268, networks)
    c.w32(c.cfg + 268, c.put(AP))
    c.w32(c.cfg + 272, c.alloc(256))
    c.w32(c.cfg + 16, c.alloc(1024))
    c.go_real(rom, patched)
    c.tk = ap.tk
    return c


def flags(c):
    return c.r32(c.cfg + WSEC) & ON, c.r32(c.scb + FLAGS) & ON


def expect(body, pn, tk, fc):
    data = frame(body, pn, tk, fc=fc, ra=AP, ta=OWN, bssid=AP, seq=0)
    return data[6:-4]


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    check_reference()
    firmware, rom = (open(p, "rb").read() for p in sys.argv[1:3])
    if len(rom) != 0xA0000 or rom[0x28A80:0x28A84].hex() != "6ef168be":
        sys.exit("This is not the ROM of the chip in an OLED Switch, as it is while Nintendo's firmware runs.")
    elf = sys.argv[3]

    # Without the call the frame leaves with a gap, and without the flags unencrypted: what Nintendo's code does.
    old = connect(firmware, rom, elf, patched=False)
    assert flags(old) == (ON, ON)
    old.send(0xD0, b"\x03\x01\x07\x00\x00\x02\x10\x00\x00")
    assert len(old.queued) == 1 and not old.queued[0][0][1] & 0x40, "encrypted without our call"
    old.w32(old.scb + FLAGS, 0)
    old.send(0xD0, b"\x03\x01\x07\x00\x00\x02\x10\x00\x00")
    assert old.queued[0][0][24:] == b"\x03\x01\x07\x00\x00\x02\x10\x00\x00" and not old.queued[0][1] & MARKED
    print("ok   Nintendo's own code sends an unencrypted answer")

    c = connect(firmware, rom, elf)
    assert flags(c) == (ON, ON), "flags not set with the key"
    lost = connect(firmware, rom, elf, wsec=4)
    assert flags(lost) == (ON, ON), "the network's flag is not put back"
    lost.send(0xD0, b"\x03\x01\x07\x00")
    assert lost.queued[0][0] == expect(b"\x03\x01\x07\x00", 1, lost.tk, 0xD0)
    pn = 0
    for fc, name in ((0xD0, "action"), (0xC0, "deauthentication"), (0xA0, "disassociation")):
        for n in (2, 6, 9, 15, 16, 17, 40, 255):
            body = bytes([3, 1]) + os.urandom(n - 2)
            c.send(fc, body)
            pn += 1
            assert len(c.queued) == 1 and not c.freed_packets, (name, n)
            got, marks, scb = c.queued[0]
            assert got == expect(body, pn, c.tk, fc), (name, n, got.hex(), expect(body, pn, c.tk, fc).hex())
            assert scb == c.scb and marks & MARKED
    print("ok   Action, deauthentication and disassociation frames leave encrypted exactly as the standard says, each "
          "with a new packet number")
    c.queued.clear()
    c.call(SEND_DELBA, c.wlc, c.scb, 5, 1, 39)
    pn += 1
    assert c.queued[0][0] == expect(struct.pack("<BBHH", 3, 2, 5 << 12 | 0x800, 39), pn, c.tk, 0xD0), c.queued
    print("ok   The ROM's own function for ending A-MPDU: the same")

    for name, fc, to in (("authentication", 0xB0, AP), ("probe request", 0x40, AP), ("group action", 0xD0, b"\xff" * 6),
                         ("other station", 0xD0, bytes.fromhex("0a0000000001"))):
        c.send(fc, b"\x03\x01\x02\x03", to)
        assert c.queued[0][0][24:] == b"\x03\x01\x02\x03" and not c.queued[0][0][1] & 0x40, name
    print("ok   Other frames: unchanged")

    # The key goes away between building a frame and queueing it: the frame must not leave.
    real_call = c.call

    def key_lost(fn, *args, **kw):
        if fn == QUEUE_MGMT:
            c.w32(c.scb + KEY, 0)
        return real_call(fn, *args, **kw)
    c.call = key_lost
    c.send(0xD0, b"\x03\x01\x07\x00\x00\x02\x10\x00\x00")
    assert not c.queued and len(c.freed_packets) == 1, "a frame without a key was sent"
    c.call = real_call
    c.w32(c.scb + KEY, c.key)
    c.send(0xD0, b"\x03\x01\x07\x00\x00\x02\x10\x00\x00")
    assert c.queued[0][0] == expect(b"\x03\x01\x07\x00\x00\x02\x10\x00\x00", pn + 1, c.tk, 0xD0)
    print("ok   A frame that can't be encrypted is freed, not sent")

    w = connect(firmware, rom, elf, akm=2)
    assert flags(w) == (0, 0), "WPA2 got the PMF flags"
    s = connect(firmware, rom, elf, akm=2, patched=False)
    for fc in (0xD0, 0xC0, 0xA0, 0xB0):
        for x in (w, s):
            x.send(fc, b"\x03\x01\x07\x00\x00\x02\x10\x00\x00")
        assert w.queued[0][0] == s.queued[0][0] and not w.queued[0][0][1] & 0x40
    print("ok   WPA2: the same frames as with Nintendo's code")
    print("deepest stack use", 0x5FF000 - c.low, "bytes")


if __name__ == "__main__":
    main()
