#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Tests the decryption of protected management frames (pmf.c) with the firmware's own receive code.

  py -3.12 chip/test/pmf.py firmware.bin chip/build/wpa3.elf     (also wpa3-diag.elf)

The WPA3 session is set up by the chip code itself, against router.py. The protected frames are made by the CCMP code
below, which is separate from the chip's and is checked against RFC 3610 first. Its management frame rules (nonce and
additional data) follow IEEE 802.11 12.5.3 and give the same result as a separate crypto library, by the rules in
hostapd's wlantest/ccmp.c, on the standard's own example (802.11-2012 M.9.2, checked below).
"""
import os, random, struct, sys

from emulate import AP, OWN, SAVED, Chip, chip_patch, four_way, router, sae
from rxlog import CCMP, ENTRY, MANAGEMENT, RECEIVE, RXOFF, SITE, Receiver
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import *

ACTION_HANDLER = 0x199B38
PASSWORD = b"correct horse battery"
ADDBA = bytes.fromhex("030001021000000000")  # block ack request: category, action, token, parameters, timeout, start
STACK_TOP = 0x5FF000


# ---- reference CCM (RFC 3610) with an 8-byte MIC and a 2-byte length -------------------------
def xor(a, b):
    return bytes(x ^ y for x, y in zip(a, b))


def ccm(key, nonce, aad, plain):
    data = struct.pack(">H", len(aad)) + aad
    data += bytes(-len(data) % 16) + plain + bytes(-len(plain) % 16)
    mac = router.aes_encrypt(key, b"\x59" + nonce + struct.pack(">H", len(plain)))
    for i in range(0, len(data), 16):
        mac = router.aes_encrypt(key, xor(mac, data[i:i + 16]))
    stream = lambda i: router.aes_encrypt(key, b"\x01" + nonce + struct.pack(">H", i))
    out = b"".join(xor(plain[i:i + 16], stream(i // 16 + 1)) for i in range(0, len(plain), 16))
    return out, xor(mac[:8], stream(0))


def check_reference():
    fips = router.aes_encrypt(bytes(range(16)), bytes.fromhex("00112233445566778899aabbccddeeff"))
    assert fips.hex() == "69c4e0d86a7b0430d8cdb78070b4c55a", "AES, FIPS 197 C.1"
    out, mic = ccm(bytes(range(0xC0, 0xD0)), bytes.fromhex("00000003020100a0a1a2a3a4a5"), bytes(range(8)),
                   bytes(range(8, 31)))
    assert out.hex() == "588c979a61c663d2f066d0c2c0f989806d5f6b61dac384", "CCM, RFC 3610 packet vector 1"
    assert mic.hex() == "17e8d12cfdf926e0", "CCM MIC, RFC 3610 packet vector 1"
    data = frame(bytes.fromhex("0200"), 1, bytes.fromhex("66ed21042f9f26d7115706e40414cf2e"), fc=0xC0,
                 ra=bytes.fromhex("020000000100"), ta=bytes.fromhex("020000000000"), bssid=bytes.fromhex("020000000000"),
                 seq=0x60)
    assert data[38:-4].hex() == "1d07cafd0409bb8bafef", "CCMP, deauthentication frame, IEEE 802.11-2012 M.9.2"


def frame(body, pn=None, key=None, fc=0x00D0, ra=OWN, ta=AP, bssid=AP, seq=0x0120, htc=b"", keyid=0):
    """PLCP, header, body and FCS. With a packet number, protected with CCMP."""
    if htc:
        fc |= 0x8000
    if pn is not None:
        fc |= 0x4000
    head = struct.pack("<HH", fc, 0) + ra + ta + bssid + struct.pack("<H", seq) + htc
    if pn is not None:
        number = pn.to_bytes(6, "big")
        aad = struct.pack("<H", fc & ~0x3800) + ra + ta + bssid + struct.pack("<H", seq & 15)
        cipher, mic = ccm(key, b"\x10" + ta + number, aad, body)
        body = bytes([number[5], number[4], 0, 0x20 | keyid << 6, number[3], number[2], number[1], number[0]])
        body += cipher + mic
    return b"\x11" * 6 + head + body + b"\xF1\xF2\xF3\xF4"


def expected(data, state, status4=2):
    """What the chip must make of a received frame: the new bytes, or None to leave it. Written from the standard."""
    if state is None or len(data) < 6 + 24:
        return None
    f = data[6:]
    fc = f[0] | f[1] << 8
    header = 28 if fc & 0x8000 else 24
    n = len(data) - (6 + header + 8 + 8 + 4)
    if fc & 0x470F != 0x4000 or fc & 0xF0 not in (0xD0, 0xC0, 0xA0) or not 2 <= n <= 512:
        return None
    c = f[header:header + 8]
    if f[4:10] != OWN or f[10:16] != AP or f[16:22] != AP or f[22] & 15 or c[3] & 0xE0 != 0x20:
        return None
    number = bytes([c[7], c[6], c[5], c[4], c[1], c[0]])
    if int.from_bytes(number, "big") <= state["pn"]:
        return None
    body = f[header + 8:header + 8 + n]
    aad = struct.pack("<H", fc & ~0x3800) + f[4:22] + struct.pack("<H", f[22] & 15)
    nonce = b"\x10" + AP + number
    stream = lambda i: router.aes_encrypt(state["key"], b"\x01" + nonce + struct.pack(">H", i))
    plain = b"".join(xor(body[i:i + 16], stream(i // 16 + 1)) for i in range(0, n, 16))
    if ccm(state["key"], nonce, aad, plain)[1] != f[header + 8 + n:header + 16 + n]:
        return None
    state["pn"] = int.from_bytes(number, "big")
    head = bytearray(f[:header])
    head[1] &= ~0x40
    if header == 28 and status4 & 3 != 2:
        del head[24:]
        head[1] &= 0x7F
    return data[:6] + bytes(head) + plain + data[-4:]


class Session(Receiver):
    """A chip with our hook (or without it), connected with WPA3 unless akm says otherwise."""

    def __init__(self, firmware, elf, patched=True, akm=8):
        super().__init__(firmware, elf, patched)
        self.ap, self.state, self.deepest = None, None, 0
        c = self.c
        self.status, self.pkt = c.alloc(RXOFF), c.alloc(96)
        self.buffer = c.alloc(2048)
        self.trace, self.handled = [], []
        c.uc.hook_add(UC_HOOK_CODE, lambda uc, at, size, _: self.trace.append(at), begin=0x199000, end=0x19AFFF)
        c.uc.hook_add(UC_HOOK_CODE, self.handler, begin=ACTION_HANDLER, end=ACTION_HANDLER)
        if akm:
            self.connect(akm)

    def connect(self, akm=8):
        c = self.c
        c.sent.clear()
        c.log.clear()
        assert c.configure(akm=akm, password=PASSWORD) == 0
        if akm == 8:
            router_side = sae(c, PASSWORD)
            self.ap = four_way(c, 8, router_side.pmk, RSN_WPA3)
        else:
            import hashlib
            self.ap = four_way(c, 2, hashlib.pbkdf2_hmac("sha1", PASSWORD, b"TestNetwork", 4096, 32), RSN_WPA2)
        assert self.ap
        self.state = {"key": self.ap.tk, "pn": 0} if akm == 8 else None

    def handler(self, uc, at, size, _):
        sp = uc.reg_read(UC_ARM_REG_SP)
        self.handled.append((self.c.r32(sp), uc.reg_read(UC_ARM_REG_R3)))  # length and start of the content

    def load(self, data, status4=2, flags=0, more=0, chain=(0, 0)):
        c = self.c
        status = bytearray(RXOFF)
        struct.pack_into("<HH", status, 0, 100, 0)
        status[4] = status4
        c.uc.mem_write(self.status, bytes(status))
        c.uc.mem_write(self.buffer, b"\x5A" * 2048)
        c.uc.mem_write(self.buffer + 64, data)
        header = bytearray(96)
        struct.pack_into("<IHH", header, 8, self.buffer + 64, len(data), flags)
        struct.pack_into("<HH", header, 20, *chain)
        struct.pack_into("<H", header, 80, more)
        c.uc.mem_write(self.pkt, bytes(header))

    def hook(self, data, **options):
        """Only our hook, from the patched branch to the entry of the firmware's function. Returns the packet."""
        c, uc = self.c, self.c.uc
        self.load(data, **options)
        before = c.r(self.pkt, 96), c.r(self.buffer, 2048), c.r(self.status, RXOFF)
        sp = STACK_TOP - 64
        uc.mem_write(sp - 2048, b"\xA5" * 2048)
        given = [c.wlc, c.osh, self.status, self.pkt]
        given += [0xCAFE0000 + i for i in range(len(SAVED))] + [0x12345678, sp, 0xABCD0001]
        for reg, value in zip(ENTRY, given):
            uc.reg_write(reg, value)
        low, high = self.buffer + 64, self.buffer + 64 + len(data)
        outside = []

        def access(uc_, kind, at, size, value, _):
            if at < low or at + size > high:
                outside.append((at - low, size))
        hooks = [uc.hook_add(t, access, begin=self.buffer, end=self.buffer + 2047)
                 for t in (UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE)]
        # Stopped by a hook: an end address is not honoured inside code the emulator has already translated.
        hooks.append(uc.hook_add(UC_HOOK_CODE, lambda u, *_: u.emu_stop(), begin=MANAGEMENT, end=MANAGEMENT))
        uc.emu_start(c.sym["pmf_entry"] | 1, STACK_TOP, count=3_000_000)
        for h in hooks:
            uc.hook_del(h)
        assert uc.reg_read(UC_ARM_REG_PC) == MANAGEMENT, "did not reach the firmware's function"
        assert [uc.reg_read(r) for r in ENTRY] == given, "registers changed"
        assert not outside, f"access outside the packet: {outside[:3]}"
        self.deepest = max(self.deepest, len(c.r(sp - 2048, 2048).lstrip(b"\xA5")))
        self.entries.clear()
        header, after = c.r(self.pkt, 96), c.r(self.buffer, 2048)
        assert c.r(self.status, RXOFF) == before[2]
        length = struct.unpack_from("<H", header, 12)[0]
        assert header[:12] + header[14:] == before[0][:12] + before[0][14:], "packet header changed"
        assert after[:64] == before[1][:64] and after[64 + len(data):] == before[1][64 + len(data):]
        if after == before[1] and header == before[0]:
            return None
        return after[64:64 + length]

    def check(self, data, **options):
        """Runs the hook and compares it with the reference."""
        short = options.get("flags", 0) & 0x2000 and options.get("more") or any(options.get("chain", ()))
        want = None if short else expected(data, self.state, options.get("status4", 2))
        got = self.hook(data, **options)
        assert got == want, (len(data), got and got.hex(), want and want.hex())
        return got


RSN_WPA3 = bytes.fromhex("301a0100000fac040100000fac040100000fac08cc000000000fac06")
RSN_WPA2 = bytes.fromhex("30140100000fac040100000fac040100000fac020c00")


def block_ack_record(firmware, elf):
    """The record's block ack frames: the first four and the last four, 9 bytes at most, nothing else."""
    d = Session(firmware, elf)
    tk, pn = d.state["key"], [0]
    secret = bytes(range(0x61, 0x6B))  # content that must never be kept

    def send(body, **options):
        pn[0] += 1
        d.c.now = 5000 + 100 * pn[0]
        assert d.hook(frame(body, pn[0], tk, **options), status4=options.get("htc") and 0 or 2) is not None
        return d.c.now

    for body, more in ((b"\x08\x00" + secret, {}), (b"\x05\x00" + secret, {}), (b"\x03\x03" + secret, {}),
                       (b"\x07\x00", {"fc": 0x00C0}), (b"\x03\x00" + secret, {"fc": 0x00A0})):
        send(body, **more)
    r = d.record()
    assert r["block_acks"] == 0 and r["raw"][248:] == bytes(len(r["raw"]) - 248), "kept a frame that is no block ack"
    response = bytes([3, 1, 9, 37, 0, 0x02, 0x10, 0, 0])
    delba = bytes([3, 2, 0x00, 0x08, 39, 0])
    wanted = [(send(ADDBA + secret), ADDBA), (send(response + secret), response), (send(delba), delba),
              (send(ADDBA[:2]), ADDBA[:2])]
    for i, more in enumerate(({"htc": b"\x55" * 4}, {}, {}, {}, {})):  # five more, the first with an HT control field
        body = bytes([3, 0, 20 + i]) + ADDBA[3:]
        wanted.append((send(body, **more), body))
    r = d.record()
    assert r["block_acks"] == 9 and r["first"] == wanted[:4], (r["block_acks"], r["first"])
    assert [r["last"][n % 4] for n in range(5, 9)] == wanted[5:], r["last"]
    assert secret[:3] not in r["raw"][248:] and tk not in r["raw"]
    print("ok   Record: block ack frames, first and last four, 9 bytes at most, nothing of other frames")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    check_reference()
    print("ok   reference AES and CCM match FIPS 197 and RFC 3610")
    firmware = open(sys.argv[1], "rb").read()
    ours, stock = Session(firmware, sys.argv[2]), Session(firmware, sys.argv[2], patched=False, akm=0)
    diagnostic = "rxlog_note" in ours.c.sym
    key = lambda: ours.state["key"]
    pn = [0]

    def next_pn():
        pn[0] += 1
        return pn[0]

    def path(s, data):
        """Delivers a frame through the whole receive function. Returns what ran and what the handler saw."""
        c = s.c
        s.load(bytes(RXOFF) + data, status4=2)
        c.uc.mem_write(s.buffer + 64 + 4, b"\x02")
        c.uc.mem_write(s.buffer + 64 + 16, struct.pack("<H", 8))
        s.trace.clear(), s.handled.clear(), s.entries.clear()
        before = struct.unpack("<256I", c.r(s.counters, 0x400))
        c.call(RECEIVE, c.wlc, s.pkt)
        counts = {4 * i: b - a for i, (a, b) in enumerate(zip(before, struct.unpack("<256I", c.r(s.counters, 0x400))))
                  if a != b}
        now, n = struct.unpack("<IH", c.r(s.pkt + 8, 6))
        handled = [(c.r(body, length), length, body - s.buffer) for length, body in s.handled]
        return list(s.trace), counts, (now - s.buffer, n), handled

    # A protected request goes the same way as an unprotected one.
    plain = path(stock, frame(ADDBA))
    assert plain[3] and plain[3][0][0] == ADDBA, "the unprotected request does not reach the action handler"
    n = next_pn()
    got = path(ours, frame(ADDBA, n, key()))
    assert got == plain, ("protected request", got[1:], plain[1:])
    ours.state["pn"] = n
    refused = path(stock, frame(ADDBA, next_pn(), key()))
    assert refused[1].get(0x1DC) == 1 and not refused[3]
    print("ok   A protected ADDBA request runs the same firmware code as an unprotected one, and reaches the action "
          "handler with the same content")
    again = path(ours, frame(ADDBA, n, key()))
    assert again == path(stock, frame(ADDBA, n, key())) and again[1].get(0x1DC) == 1
    print("ok   A repeated packet number goes on unchanged and is dropped by the firmware")

    for fc, name in ((0xD0, "action"), (0xC0, "deauthentication"), (0xA0, "disassociation")):
        for length in (2, 3, 9, 15, 16, 17, 31, 32, 33, 255, 256, 511, 512):
            body = bytes([3, 0]) + os.urandom(length - 2)
            assert ours.check(frame(body, next_pn(), key(), fc=fc)) == frame(body, fc=fc), (name, length)
    print("ok   Action, deauthentication and disassociation, bodies of 2 to 512 bytes, are decrypted exactly")
    for bits in (0x0800, 0x1000, 0x2000, 0x3800):
        assert ours.check(frame(ADDBA, next_pn(), key(), fc=0xD0 | bits, seq=0xFFF0))
    for status4, kept in ((2, True), (1, False), (3, False), (0, False)):
        out = ours.check(frame(ADDBA, next_pn(), key(), htc=b"\x55\x66\x77\x88"), status4=status4)
        assert out == frame(ADDBA, htc=b"\x55\x66\x77\x88" if kept else b""), status4
        ref = path(stock, frame(ADDBA, htc=b"\x55\x66\x77\x88" if kept else b""))
        assert ref[3][0][0] == ADDBA
    ours.state["pn"] = pn[0] = 0xFFFF_FF00_0000
    assert ours.check(frame(ADDBA, next_pn(), key()))
    print("ok   Retry, power and more-data bits, sequence numbers, HT control, large packet numbers")

    rejects = [
        ("key id " + str(i), dict(keyid=i)) for i in (1, 2, 3)
    ] + [
        ("other transmitter", dict(ta=bytes.fromhex("0a0000000001"))),
        ("other network", dict(bssid=bytes.fromhex("0a0000000001"))),
        ("other receiver", dict(ra=bytes.fromhex("0a0000000001"))),
        ("multicast", dict(ra=b"\xff" * 6)),
        ("fragment 1", dict(seq=0x0121)),
        ("more fragments", dict(fc=0x04D0)),
        ("to DS", dict(fc=0x01D0)),
        ("another subtype", dict(fc=0x00E0)),
        ("probe response", dict(fc=0x0050)),
        ("data frame", dict(fc=0x0008)),
    ]
    for name, change in rejects:
        data = frame(ADDBA, next_pn(), key(), **change)
        assert ours.check(data) is None, name
    good = frame(ADDBA, next_pn(), key())
    for at in range(len(good) - 4 - 8 - len(ADDBA) - 8, len(good) - 4):  # CCMP header, content and MIC
        for bit in (1, 0x80):
            bad = good[:at] + bytes([good[at] ^ bit]) + good[at + 1:]
            if at - 30 not in (2,) and not (at - 30 == 3 and bit == 1):  # reserved bits of the CCMP header
                assert ours.check(bad) is None, (at, bit)
    for i, bit in ((0, 0x10), (4, 0x10), (10, 0x10), (16, 0x10), (22, 1)):  # covered by the MIC or an address check
        assert ours.check(good[:6 + i] + bytes([good[6 + i] ^ bit]) + good[7 + i:]) is None, i
    assert ours.check(frame(ADDBA, next_pn(), os.urandom(16))) is None, "wrong key"
    assert ours.check(frame(ADDBA, pn[0], key()), more=100, flags=0x2000) is None, "split"
    assert ours.check(frame(ADDBA, pn[0], key()), chain=(1, 0)) is None, "chained"
    assert ours.check(frame(ADDBA, pn[0], key()), chain=(0, 1)) is None, "linked"
    assert ours.check(frame(ADDBA, next_pn(), key()), flags=0x2000), "the flag alone does not mean split"
    assert ours.check(frame(ADDBA, ours.state["pn"], key())) is None, "replay"
    assert ours.check(frame(ADDBA, 1, key())) is None, "old packet number"
    assert ours.check(frame(os.urandom(513), next_pn(), key())) is None, "too large"
    assert ours.check(frame(b"\x07", next_pn(), key())) is None, "too small"
    print("ok   Every altered byte of CCMP header, content and MIC, other keys, addresses and frame types, split and "
          "chained packets, replays: unchanged")

    whole = frame(bytes(range(256)) * 2, next_pn(), key())
    rng = random.Random(1)
    for length in range(601):
        data = (whole + bytes(100))[:length]
        ours.check(data)
        noise = bytearray(rng.randbytes(length))
        noise[6:30] = whole[6:30][:max(0, length - 6)]
        assert ours.check(bytes(noise[:length])) is None, length
    print("ok   Every length from 0 to 600")

    accepted = 0
    for i in range(1500):
        number = next_pn()
        body = rng.randbytes(rng.choice((2, 9, 16, 40)))
        data = bytearray(frame(body, number, key(), fc=rng.choice((0xD0, 0xC0, 0xA0)),
                               htc=rng.choice((b"", b"", b"abcd")), seq=rng.randrange(4096) << 4))
        for _ in range(rng.choice((0, 1, 1, 2, 4))):
            data[rng.randrange(min(len(data), rng.choice((12, 36, len(data)))))] ^= 1 << rng.randrange(8)
        if rng.random() < 0.1:
            del data[rng.randrange(len(data)):]
        accepted += ours.check(bytes(data), status4=rng.randrange(4)) is not None
    assert 300 < accepted < 1400, accepted
    print(f"ok   1500 altered frames agree with the reference ({accepted} accepted)")

    # Keys: change, wipe, and the cases with none.
    old, high = key(), ours.state["pn"]
    plumb = lambda tk: ours.c.call("__wrap_switch_a3_wpa_plumb_tk", ours.c.wlc, ours.c.cfg, ours.c.put(tk), 16, 4,
                                   ours.c.put(AP))
    plumb(old)
    assert ours.check(frame(ADDBA, high, old)) is None, "the same key again opened old packet numbers"
    new = os.urandom(16)
    plumb(new)
    assert ours.c.keys["tk"] == new, "the hardware did not get the key"
    ours.state = {"key": new, "pn": 0}
    assert ours.check(frame(ADDBA, high + 5, old)) is None, "old key"
    assert ours.check(frame(ADDBA, 1, new))
    pmf, size = ours.c.sym["pmf"], 200
    assert new in ours.c.r(pmf, size)
    for name, wipe in (("clear", lambda: ours.c.configure(op=0)),
                       ("down", lambda: ours.c.call(ours.c.modules["nx_wpa3"][3], ours.c.modules["nx_wpa3"][1])),
                       ("new setting", lambda: ours.c.configure(password=PASSWORD))):
        if name != "clear":  # armed again by the setting below
            assert ours.c.configure(password=PASSWORD) == 0
            plumb(new)
        assert new in ours.c.r(pmf, size), name
        wipe()
        assert new[:4] not in ours.c.r(pmf, size) and new not in ours.c.r(0x20E7DC, 16384), name + ": key left"
        ours.state = None
        assert ours.check(frame(ADDBA, 100, new)) is None, name
    assert ours.c.configure(op=2) == 0
    print("ok   New key replaces the old one and its counter, the same key keeps the counter, and clear, down and a "
          "new setting wipe it")

    for name, session in (("no session", Session(firmware, sys.argv[2], akm=0)),
                          ("WPA2", Session(firmware, sys.argv[2], akm=2))):
        tk = session.c.keys.get("tk", os.urandom(16))
        data = frame(ADDBA, 1, tk)
        assert session.check(data) is None, name
        assert path(session, data) == path(stock, data), name
    print("ok   Without a session, and with WPA2: unchanged")

    if diagnostic:
        d = Session(firmware, sys.argv[2])
        tk = d.state["key"]
        results = lambda: (d.record()["total"], d.record()["result"])
        base = results()
        d.hook(frame(ADDBA, 1, tk))
        d.hook(frame(ADDBA, 2, os.urandom(16)))
        d.hook(frame(ADDBA, 1, tk))
        d.hook(frame(ADDBA, 9, tk, keyid=1))
        d.hook(frame(ADDBA))
        after = results()
        assert [b - a for a, b in zip(base[1], after[1])] == [1, 1, 1, 1] and after[0] - base[0] == 4, (base, after)
        raw = d.record()["raw"]
        assert tk not in raw, "key in the record"
        r = d.record()
        assert r["block_acks"] == 1 and r["first"][0][1] == r["last"][0][1] == ADDBA and r["last"][1] == (0, b""), r
        print("ok   Record: decrypted, MIC failed, replayed and not handled add up to the total; no key in it")
        block_ack_record(firmware, sys.argv[2])
    print(f"our hook uses at most {ours.deepest} bytes of stack")


if __name__ == "__main__":
    main()
