#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Listen to the Switch's Wi-Fi packets on Linux and report the channel width really used.

  sudo python3 widthcheck.py --mac AA:BB:CC:DD:EE:FF --channel 100

Only listens, never transmits. Reads packet headers and connection setup messages, never
contents. The Wi-Fi card is offline while this runs and is put back afterwards.
Needs root, the 'iw' command, and a card that supports monitor mode. Standard library only.
"""
import argparse, collections, re, shutil, socket, struct, subprocess, sys, time
from pathlib import Path

# Radiotap fields in order: (size, alignment)
FIELDS = [(8, 8), (1, 1), (1, 1), (4, 2), (2, 2), (1, 1), (1, 1), (2, 2), (2, 2), (2, 2), (1, 1), (1, 1), (1, 1),
          (1, 1), (2, 2), (2, 2), (1, 1), (1, 1), (8, 4), (3, 1), (8, 4), (12, 2)]
BITS = [0.5, 1, 1.5, 2, 3, 4, 4.5, 5, 6, 20 / 3]  # data bits per subcarrier for each MCS


def vht_rate(width, nss, mcs, short_gi):
    carriers = {20: 52, 40: 108, 80: 234, 160: 468}[width]
    return carriers * BITS[mcs] * nss / (3.6 if short_gi else 4) if mcs < 10 else 0


def radiotap(pkt):
    """Returns (header length, bad checksum, width, rate in Mbit/s, kind)."""
    length, present = struct.unpack_from("<HI", pkt, 2)
    pos, word = 8, present
    while word & 0x80000000:  # extra presence words
        word = struct.unpack_from("<I", pkt, pos)[0]
        pos += 4
    bad, width, rate, kind = False, None, None, None
    for bit, (size, align) in enumerate(FIELDS):
        if not present >> bit & 1:
            continue
        pos = (pos + align - 1) // align * align
        if bit == 1:
            bad = bool(pkt[pos] & 0x40)
        elif bit == 2:
            width, rate, kind = 20, pkt[pos] / 2, "legacy"
        elif bit == 19:
            known, flags, mcs = pkt[pos:pos + 3]
            if known & 1 and mcs < 32:
                width, kind = 40 if flags & 3 == 1 else 20, "n"
                rate = vht_rate(width, mcs // 8 + 1, mcs % 8, flags & 4)
        elif bit == 21:
            known, flags, bw, user = struct.unpack_from("<HBBB", pkt, pos)
            if known & 0x40:
                bw &= 31
                width, kind = 20 if bw == 0 else 40 if bw < 4 else 80 if bw < 11 else 160, "ac"
                if user & 15:
                    rate = vht_rate(width, user & 15, user >> 4, flags & 4)
        pos += size
    return length, bad, width, rate, kind


def elements(body):
    pos = 0
    while pos + 2 <= len(body):
        size = body[pos + 1]
        if pos + 2 + size > len(body):
            return
        yield body[pos], body[pos + 2:pos + 2 + size]
        pos += 2 + size


def describe(body):
    """The width-related parts of a connection setup message."""
    out = {}
    for eid, d in elements(body):
        if eid == 45 and len(d) >= 2:
            out["n_40mhz_supported"] = bool(d[0] & 2)
        elif eid == 61 and len(d) >= 2:
            out["n_40mhz_in_use"] = bool(d[1] & 4)
        elif eid == 191 and len(d) >= 4:
            out["ac_supported"] = True  # ac always includes 80 MHz unless limited below
        elif eid == 192 and d:
            out["ac_80mhz_in_use"] = d[0] >= 1
        elif eid == 199 and d:
            out["asks_for_max_mhz"] = [20, 40, 80, 160][d[0] & 3]
    return out


class Stats:
    def __init__(self, mac):
        self.mac = mac
        self.data = {"from Switch": collections.Counter(), "to Switch": collections.Counter()}
        self.best = collections.defaultdict(float)
        self.setup = {}
        self.heard = 0
        self.damaged = 0
        self.kinds = collections.Counter()
        self.others = collections.Counter()  # fast packets of other devices: shows what the card can hear

    def add(self, pkt):
        if len(pkt) < 8 or pkt[0] != 0:
            return
        size, bad, width, rate, kind = radiotap(pkt)
        frame = pkt[size:]
        if len(frame) < 10:
            return
        ftype, sub = frame[0] >> 2 & 3, frame[0] >> 4
        to, sender = frame[4:10], frame[10:16]
        if self.mac not in (to, sender):
            if kind in ("n", "ac"):
                self.others[kind, width] += 1
            return
        # A damaged packet still has a valid radio header, and a full address match is no accident.
        self.heard += 1
        self.damaged += bad
        self.kinds[("setup", "control", "data", "other")[ftype], sender == self.mac] += 1
        if ftype == 0 and sub in (0, 1, 2, 3, 4) and not bad:
            skip = 24 + {0: 4, 1: 6, 2: 10, 3: 6, 4: 0}[sub]
            found = describe(frame[skip:])
            name = {0: "Switch asked for", 2: "Switch asked for", 4: "Switch scan says"}.get(sub, "Router answered")
            if self.setup.get(name) != found:
                print(f"{name}: {found}")
            self.setup[name] = found
        elif ftype == 2 and not sub & 4:  # data that carries something
            way = "from Switch" if sender == self.mac else "to Switch"
            self.data[way][(kind, width)] += 1
            if rate:
                self.best[way, kind, width] = max(self.best[way, kind, width], rate)

    def report(self):
        lines = [f"packets heard: {self.heard} ({self.damaged} damaged)"]
        for (kind, sent), n in self.kinds.most_common():
            lines.append(f"  {n} {kind}, {'from' if sent else 'to'} the Switch")
        for (kind, width), n in self.others.most_common():
            lines.append(f"  other devices: {n} fast packets at {width} MHz ({kind})")
        for who, found in self.setup.items():
            lines.append(f"{who}: " + (", ".join(f"{k}={v}" for k, v in found.items()) or "no width information"))
        fast = collections.Counter()
        for way, counts in self.data.items():
            for (kind, width), n in counts.most_common():
                best = self.best.get((way, kind, width))
                name = f"{width} MHz ({kind})" if width else "width not reported by this card"
                lines.append(f"{way}: {n} data packets at {name}" + (f", top rate {best:.1f} Mbit/s" if best else ""))
                if kind in ("n", "ac"):
                    fast[width] += n
        if sum(fast.values()) >= 100:
            width, n = max(fast.items(), key=lambda i: i[1])
            lines.append(f"RESULT: mostly {width} MHz ({100 * n / sum(fast.values()):.0f}% of fast data packets); "
                         f"widest seen {max(fast)} MHz")
        elif self.setup:
            lines.append("RESULT: too few fast data packets, but the connection messages above still count")
        else:
            lines.append("RESULT: not enough packets. See the notes in docs/components/widthcheck.md")
        return "\n".join(lines)


def run(*cmd, check=True):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(f"'{' '.join(cmd)}' failed: {(p.stderr or p.stdout).strip()}")
    return p.stdout


def card_info(iface):
    """Driver name and how many streams the card receives, which decides what it can decode."""
    driver = Path(f"/sys/class/net/{iface}/device/driver")
    name = driver.resolve().name if driver.exists() else "unknown"
    phy = Path(f"/sys/class/net/{iface}/phy80211/name")
    text = run("iw", "phy", phy.read_text().strip(), "info", check=False) if phy.exists() else ""
    rx = re.search(r"VHT RX MCS set:(.*?)VHT", text, re.S)
    streams = len(re.findall(r"streams: MCS", rx[1])) if rx else 0
    return f"card: {name}, " + (f"802.11ac with {streams} streams" if streams else "no 802.11ac support reported")


def tune_args(channel, width):
    freq = 2407 + 5 * channel if channel < 14 else 5000 + 5 * channel
    if width == 20 or channel < 36:
        return [str(freq), "20"]
    span = {40: 8, 80: 16}[width]
    first = (149 if channel >= 149 else 36) + (channel - (149 if channel >= 149 else 36)) // span * span
    return [str(freq), str(width), str(5000 + 5 * (first + span // 2 - 2))]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mac", required=True, help="the Switch's MAC address (System Settings > Internet)")
    ap.add_argument("--channel", type=int, default=100, help="the router's channel (default 100)")
    ap.add_argument("--iface", help="Wi-Fi card to use; found automatically if there is only one")
    ap.add_argument("--secs", type=int, default=180, help="how long to listen (default 180); Ctrl+C stops early")
    args = ap.parse_args()
    if not re.fullmatch(r"([0-9A-Fa-f]{2}[:-]?){5}[0-9A-Fa-f]{2}", args.mac):
        ap.error("--mac should look like AA:BB:CC:DD:EE:FF")
    mac = bytes.fromhex(re.sub("[:-]", "", args.mac))
    if not sys.platform.startswith("linux"):
        sys.exit("This only works on Linux.")
    if __import__("os").geteuid() != 0:
        sys.exit("Run it with sudo.")
    if not shutil.which("iw"):
        sys.exit("Install 'iw' first, for example: sudo apt install iw")
    cards = re.findall(r"Interface (\S+)", run("iw", "dev"))
    iface = args.iface or (cards[0] if len(cards) == 1 else None)
    if not iface:
        sys.exit(f"Choose a Wi-Fi card with --iface. Found: {', '.join(cards) or 'none'}")
    if iface not in cards:
        sys.exit(f"{iface} is not a Wi-Fi card. Found: {', '.join(cards) or 'none'}")

    nm = shutil.which("nmcli") is not None
    stats = Stats(mac)
    card = card_info(iface)
    print(card)
    try:
        if nm:
            run("nmcli", "device", "set", iface, "managed", "no", check=False)
            time.sleep(1)
        run("ip", "link", "set", iface, "down")
        run("iw", "dev", iface, "set", "type", "monitor")
        run("iw", "dev", iface, "set", "monitor", "fcsfail", "control", "otherbss", check=False)
        run("ip", "link", "set", iface, "up")
        for width in (80, 40, 20):
            try:
                run("iw", "dev", iface, "set", "freq", *tune_args(args.channel, width))
                break
            except RuntimeError as e:
                if width == 20:
                    raise
                print(f"This card can't listen at {width} MHz here, trying narrower. ({e})")
        if Path(f"/sys/class/net/{iface}/type").read_text().strip() != "803":
            raise RuntimeError("this card does not give packet details in monitor mode")
        sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
        sock.bind((iface, 0))
        sock.settimeout(1)
        print(f"Listening on channel {args.channel} at {width} MHz for {args.secs} s. Now:")
        print("  1. Turn airplane mode on and off on the Switch 3 times, letting it reconnect each time.")
        print("  2. Open the probe app and run the speed test.")
        end = time.monotonic() + args.secs
        while time.monotonic() < end:
            try:
                stats.add(sock.recv(1024))
            except socket.timeout:
                pass
            except (struct.error, IndexError):
                pass  # damaged packet
        listened = True
    except KeyboardInterrupt:
        listened = True
    except (RuntimeError, OSError) as e:
        listened = False
        print(f"Could not listen: {e}")
    finally:
        run("ip", "link", "set", iface, "down", check=False)
        run("iw", "dev", iface, "set", "type", "managed", check=False)
        run("ip", "link", "set", iface, "up", check=False)
        if nm:
            run("nmcli", "device", "set", iface, "managed", "yes", check=False)
    if not listened:
        sys.exit(1)
    text = f"channel {args.channel}, listened at {width} MHz\n{card}\n{stats.report()}"
    print("\n" + text)
    Path("widthcheck.txt").write_text(text + "\n")
    print("Saved widthcheck.txt (no addresses or network names in it)")


if __name__ == "__main__":
    main()
