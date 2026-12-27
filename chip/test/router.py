# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""A simulated WPA2/WPA3 router, written from IEEE 802.11 and not from the code under test.

For testing only: it is slow and not hardened. Run this file to check it against published values.
"""
import hashlib, hmac, os

P = 2**256 - 2**224 + 2**192 + 2**96 - 1
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
R = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


# ---- P-256 -------------------------------------------------------------------------------
def add(a, b):
    if a is None or b is None:
        return b if a is None else a
    if a[0] == b[0]:
        if (a[1] + b[1]) % P == 0:
            return None
        m = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, P)
    else:
        m = (b[1] - a[1]) * pow(b[0] - a[0], -1, P)
    x = (m * m - a[0] - b[0]) % P
    return x, (m * (a[0] - x) - a[1]) % P


def mul(k, point):
    out = None
    while k:
        if k & 1:
            out = add(out, point)
        point = add(point, point)
        k >>= 1
    return out


def neg(a):
    return a[0], -a[1] % P


def rhs(x):
    return (x * x * x - 3 * x + B) % P


def sqrt(v):
    y = pow(v, (P + 1) // 4, P)
    return y if y * y % P == v % P else None


def sswu(u):
    """Simplified SWU map, 802.11 12.4.4.2.3."""
    z = -10 % P
    m = (z * z * pow(u, 4, P) + z * u * u) % P
    t = pow(m, P - 2, P)
    x = B * pow(z * -3, -1, P) % P if m == 0 else -B * pow(-3, -1, P) * (1 + t) % P
    y = sqrt(rhs(x))
    if y is None:
        x = z * u * u * x % P
        y = sqrt(rhs(x))
    return x, y if y % 2 == u % 2 else P - y


# ---- hashes ------------------------------------------------------------------------------
def b32(n):
    return n.to_bytes(32, "big")


def num(b):
    return int.from_bytes(b, "big")


def h256(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def kdf(key, label, context, bits):
    out = b"".join(h256(key, i.to_bytes(2, "little") + label + context + bits.to_bytes(2, "little"))
                   for i in range(1, bits // 256 + 2))
    return out[:bits // 8]


def hkdf_expand(prk, info, n):
    out = last = b""
    while len(out) < n:
        last = h256(prk, last + info + bytes([len(out) // 32 + 1]))
        out += last
    return out[:n]


# ---- AES-128 (FIPS 197), key wrap (RFC 3394), CMAC (RFC 4493) ------------------------------
def _tables():
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i] = exp[i + 255] = x
        log[x] = i
        x ^= x << 1 ^ (0x11B if x & 0x80 else 0)
    box = []
    for i in range(256):
        v = exp[255 - log[i]] if i else 0
        s = v
        for r in range(1, 5):
            s ^= (v << r | v >> 8 - r) & 0xFF
        box.append(s ^ 0x63)
    return exp, log, box


EXP, LOG, SBOX = _tables()
INV = [SBOX.index(i) for i in range(256)]


def gm(a, b):
    return EXP[LOG[a] + LOG[b]] if a and b else 0


def round_keys(key):
    w = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = w[-1]
        if i % 4 == 0:
            t = [SBOX[t[1]] ^ rcon, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]]
            rcon = gm(rcon, 2)
        w.append([a ^ b for a, b in zip(w[-4], t)])
    return [sum(w[i:i + 4], []) for i in range(0, 44, 4)]


def mix(s, c):
    return [gm(s[i & ~3], c[-(i % 4) % 4]) ^ gm(s[i & ~3 | 1], c[(1 - i) % 4]) ^ gm(s[i & ~3 | 2], c[(2 - i) % 4]) ^
            gm(s[i | 3], c[(3 - i) % 4]) for i in range(16)]


def aes_encrypt(key, block):
    k = round_keys(key)
    s = [a ^ b for a, b in zip(block, k[0])]
    for r in range(1, 11):
        s = [SBOX[s[(i + 4 * (i % 4)) % 16]] for i in range(16)]
        if r < 10:
            s = mix(s, (2, 3, 1, 1))
        s = [a ^ b for a, b in zip(s, k[r])]
    return bytes(s)


def aes_decrypt(key, block):
    k = round_keys(key)
    s = [a ^ b for a, b in zip(block, k[10])]
    for r in range(9, -1, -1):
        s = [INV[s[(i - 4 * (i % 4)) % 16]] for i in range(16)]
        s = [a ^ b for a, b in zip(s, k[r])]
        if r:
            s = mix(s, (14, 11, 13, 9))
    return bytes(s)


def wrap(kek, data):
    a, r = b"\xA6" * 8, [data[i:i + 8] for i in range(0, len(data), 8)]
    for t in range(6 * len(r)):
        i = t % len(r)
        c = aes_encrypt(kek, a + r[i])
        a, r[i] = (num(c[:8]) ^ t + 1).to_bytes(8, "big"), c[8:]
    return a + b"".join(r)


def unwrap(kek, data):
    a, r = data[:8], [data[i:i + 8] for i in range(8, len(data), 8)]
    for t in reversed(range(6 * len(r))):
        i = t % len(r)
        c = aes_decrypt(kek, (num(a) ^ t + 1).to_bytes(8, "big") + r[i])
        a, r[i] = c[:8], c[8:]
    return b"".join(r) if a == b"\xA6" * 8 else None


def cmac(key, data):
    def dbl(b):
        n = num(b) << 1
        return ((n & (1 << 128) - 1) ^ (0x87 if n >> 128 else 0)).to_bytes(16, "big")
    k = dbl(aes_encrypt(key, bytes(16)))
    full = bool(data) and len(data) % 16 == 0
    if not full:
        k = dbl(k)
        data += b"\x80" + bytes(-(len(data) + 1) % 16)
    data = data[:-16] + bytes(a ^ b for a, b in zip(data[-16:], k))
    x = bytes(16)
    for i in range(0, len(data), 16):
        x = aes_encrypt(key, bytes(a ^ b for a, b in zip(x, data[i:i + 16])))
    return x


# ---- SAE (802.11 12.4) ---------------------------------------------------------------------
def pwe_loop(password, a, b):
    """Hunting and pecking, 12.4.4.2.2."""
    for counter in range(1, 256):
        seed = h256(max(a, b) + min(a, b), password + bytes([counter]))
        x = num(kdf(seed, b"SAE Hunting and Pecking", b32(P), 256))
        y = sqrt(rhs(x)) if x < P else None
        if y is not None:
            return x, y if y % 2 == seed[-1] % 2 else P - y


def pwe_h2e(password, ssid, a, b, ident=b""):
    """Hash to element, 12.4.4.2.3 and 12.4.4.3.3. Returns (PT, PWE)."""
    seed = h256(ssid, password + ident)
    u1 = num(hkdf_expand(seed, b"SAE Hash to Element u1 P1", 48)) % P
    u2 = num(hkdf_expand(seed, b"SAE Hash to Element u2 P2", 48)) % P
    pt = add(sswu(u1), sswu(u2))
    val = num(h256(bytes(32), max(a, b) + min(a, b))) % (R - 1) + 1
    return pt, mul(val, pt)


class Sae:
    def __init__(self, password, ssid, own, peer, h2e, rand=None, mask=None):
        self.h2e = h2e
        self.pwe = pwe_h2e(password, ssid, own, peer)[1] if h2e else pwe_loop(password, own, peer)
        self.rand = rand or num(os.urandom(32)) % (R - 2) + 2
        mask = mask or num(os.urandom(32)) % (R - 2) + 2
        self.scalar = (self.rand + mask) % R
        self.element = neg(mul(mask, self.pwe))

    def pair(self):
        return b32(self.scalar) + b32(self.element[0]) + b32(self.element[1])

    def commit(self):
        return b"\x13\x00" + self.pair()

    def peer(self, body):
        if body[:2] != b"\x13\x00" or len(body) < 98:
            raise ValueError("bad commit")
        self.peer_pair = body[2:98]
        s, x, y = (num(self.peer_pair[i:i + 32]) for i in (0, 32, 64))
        if not 1 < s < R or y * y % P != rhs(x):
            raise ValueError("commit is not a valid scalar and point")
        k = mul(self.rand, add(mul(s, self.pwe), (x, y)))
        total = b32((self.scalar + s) % R)
        keys = kdf(h256(bytes(32), b32(k[0])), b"SAE KCK and PMK", total, 512)
        self.kck, self.pmk, self.pmkid = keys[:32], keys[32:], total[:16]

    def confirm(self, n=1):
        n = n.to_bytes(2, "little")
        return n + h256(self.kck, n + self.pair() + self.peer_pair)

    def check(self, body):
        return hmac.compare_digest(body[2:34], h256(self.kck, body[:2] + self.peer_pair + self.pair()))


# ---- 4-way handshake (802.11 12.7.6) ---------------------------------------------------------
class FourWay:
    """The router's side. akm is 2 (WPA2-PSK) or 8 (SAE)."""

    def __init__(self, akm, pmk, own, peer):
        self.akm, self.pmk, self.own, self.peer = akm, pmk, own, peer
        self.anonce, self.gtk, self.igtk = os.urandom(32), os.urandom(16), os.urandom(16)
        self.replay, self.ptk = 0, None

    def mic(self, frame):
        frame = frame[:81] + bytes(16) + frame[97:]
        return cmac(self.ptk[:16], frame) if self.akm == 8 else \
            hmac.new(self.ptk[:16], frame, hashlib.sha1).digest()[:16]

    def frame(self, info, data=b"", nonce=None, sign=True):
        self.replay += 1
        info |= 0 if self.akm == 8 else 2
        body = (b"\x02" + info.to_bytes(2, "big") + (16).to_bytes(2, "big") + self.replay.to_bytes(8, "big") +
                (nonce or bytes(32)) + bytes(16) + bytes(8) + bytes(8) + bytes(16) + len(data).to_bytes(2, "big") + data)
        f = b"\x02\x03" + len(body).to_bytes(2, "big") + body
        return f[:81] + self.mic(f) + f[97:] if sign else f

    def m1(self):
        return self.frame(0x0088, nonce=self.anonce, sign=False)

    def on_m2(self, f):
        """Returns the client's elements, or None if the password (MIC) is wrong."""
        snonce = f[17:49]
        context = (min(self.own, self.peer) + max(self.own, self.peer) + min(self.anonce, snonce) +
                   max(self.anonce, snonce))
        label = b"Pairwise key expansion"
        if self.akm == 8:
            self.ptk = kdf(self.pmk, label, context, 384)
        else:
            self.ptk = b"".join(hmac.new(self.pmk, label + b"\0" + context + bytes([i]), hashlib.sha1).digest()
                                for i in range(3))[:48]
        ok = hmac.compare_digest(self.mic(f), f[81:97]) and num(f[9:17]) == self.replay
        return f[99:99 + num(f[97:99])] if ok else None

    def kdes(self):
        data = b"\xdd\x16\x00\x0f\xac\x01\x01\x00" + self.gtk
        if self.akm == 8:
            data += b"\xdd\x1c\x00\x0f\xac\x09\x04\x00" + bytes(6) + self.igtk
        if len(data) % 8:
            data += b"\xdd" + bytes(-(len(data) + 1) % 8)
        return wrap(self.ptk[16:32], data)

    def m3(self):
        return self.frame(0x13C8, self.kdes(), self.anonce)

    def group(self):
        self.gtk, self.igtk = os.urandom(16), os.urandom(16)
        return self.frame(0x1380, self.kdes())

    def on_ack(self, f):
        return hmac.compare_digest(self.mic(f), f[81:97]) and num(f[9:17]) == self.replay

    @property
    def tk(self):
        return self.ptk[32:48]


# ---- published values ------------------------------------------------------------------------
def selftest():
    x = bytes.fromhex
    checks = {}
    checks["AES-128, FIPS 197 C.1"] = (
        aes_encrypt(x("000102030405060708090a0b0c0d0e0f"), x("00112233445566778899aabbccddeeff")).hex()
        == "69c4e0d86a7b0430d8cdb78070b4c55a"
        and aes_decrypt(x("000102030405060708090a0b0c0d0e0f"), x("69c4e0d86a7b0430d8cdb78070b4c55a")).hex()
        == "00112233445566778899aabbccddeeff")
    w = wrap(x("000102030405060708090A0B0C0D0E0F"), x("00112233445566778899AABBCCDDEEFF"))
    checks["Key wrap, RFC 3394 4.1"] = (
        w.hex() == "1fa68b0a8112b447aef34bd8fb5a7b829d3e862371d2cfe5"
        and unwrap(x("000102030405060708090A0B0C0D0E0F"), w).hex() == "00112233445566778899aabbccddeeff")
    k = x("2b7e151628aed2a6abf7158809cf4f3c")
    checks["CMAC, RFC 4493"] = (
        cmac(k, b"").hex() == "bb1d6929e95937287fa37d129b756746"
        and cmac(k, x("6bc1bee22e409f96e93d7e117393172a")).hex() == "070a16b46b4d4144f79bdd9dd04a287c")
    checks["P-256 generator order"] = mul(R, G) is None and mul(R - 1, G) == neg(G)
    u0 = 0xAD5342C66A6DD0FF080DF1DA0EA1C04B96E0330DD89406465EEBA11582515009
    u1 = 0x8C0F1D43204BD6F6EA70AE8013070A1518B43873BCD850AAFA0A9E220E2EEA5A
    checks["Map to curve, RFC 9380 J.1.1"] = (
        add(sswu(u0), sswu(u1))[0] == 0x2C15230B26DBC6FC9A37051158C95B79656E17A1A920B11394CA91C44247D3E4)
    checks["PBKDF2, IEEE 802.11 J.4.2"] = (
        hashlib.pbkdf2_hmac("sha1", b"password", b"IEEE", 4096, 32).hex()
        == "f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e")
    # IEEE 802.11 J.10 (also used by hostapd's tests); the password there has the identifier appended.
    rand = 0x992465FD3DAA3C60AA6565B7F62A2A7F2E12DD12F198FAF4FBED89D7FF1ACE94
    mask = 0x9507A90F777A044D6A0830B91EA3D5DD70BECE44E1ACFFB86983B5E1BF9FB322
    commit = ("13002e2c0f0db52440ad146d967114ce005ce1eab0aa2c2e5c2871b774f6c257"
              "5c65d5ad9e00829707aa36ba8b859738fc961d08243505f47c035376d7ac4bc8"
              "d7b95083bf43827d0fc31ed778dd3671fd21a46d1091d64b6f9a1e1272621325"
              "dbe1")
    macs = x("4d3f2fffe387"), x("a5d8aa958e3c")
    checks["SAE commit, IEEE 802.11 J.10"] = any(
        Sae(pw, b"byteme", *macs, False, rand, mask).commit().hex() == commit
        for pw in (b"mekmitasdigoat", b"mekmitasdigoatpsk4internet"))
    pt, pwe = pwe_h2e(b"mekmitasdigoat", b"byteme", x("00095b66ec1e"), x("000b6bd90246"), b"psk4internet")
    checks["SAE hash to element, IEEE 802.11 J.10"] = (
        pt[0] == 0xB6E38C98750C684B5D17C3D8C9A4100B39931279187CA6CCED5F37EF46DDFA97
        and pwe[0] == 0xC93049B9E64000F848201649E999F2B5C22DEA69B5632C9DF4D633B8AA1F6C1E)
    return checks


if __name__ == "__main__":
    for name, ok in selftest().items():
        print("ok  " if ok else "FAIL", name)
