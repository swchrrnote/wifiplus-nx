#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
"""Drives NX WLAN Probe's speed tests from the PC and saves the results.

  py -3 speedtest.py --label ch36-80mhz            find the Switch automatically
  py -3 speedtest.py 192.168.1.50 --label lan      or give the address it shows

All tests are run in 3 rounds (--runs), and the results are the middle run of each.
Standard library only. All connections go out from the PC, so no firewall rule is needed.
"""
import argparse, ipaddress, json, re, socket, statistics, struct, subprocess, sys, threading, time
from datetime import datetime
from pathlib import Path

CTRL_PORT, DATA_PORT = 52420, 52421
DGRAM = 1472
RESULTS = Path(__file__).resolve().parent.parent / "results"


class Control:
    def __init__(self, ip):
        self.ip = ip
        self.sock = socket.create_connection((ip, CTRL_PORT), timeout=5)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.file = self.sock.makefile("rb")

    def send(self, line):
        self.sock.sendall(line.encode() + b"\n")

    def reply(self, timeout=20):
        self.sock.settimeout(timeout)
        line = self.file.readline()
        if not line:
            raise ConnectionError("the Switch closed the connection")
        data = json.loads(line)
        if "error" in data:
            raise RuntimeError(f"Switch reported: {data['error']}")
        return data

    def ask(self, line, timeout=20):
        self.send(line)
        return self.reply(timeout)


def local_ipv4():
    try:
        return sorted({a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    except OSError:
        return [""]


def discover():
    """Broadcast from every adapter; the Switch answers directly."""
    socks = []
    for ip in local_ipv4():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.3)
        try:
            s.bind((ip, 0))
            socks.append(s)
        except OSError:
            s.close()
    try:
        for _ in range(5):
            for s in socks:
                try:
                    s.sendto(b"NXWLAN?", ("255.255.255.255", CTRL_PORT))
                except OSError:
                    pass
            for s in socks:
                try:
                    data, addr = s.recvfrom(64)
                    if data == b"NXWLAN!":
                        return addr[0]
                except OSError:
                    pass
    finally:
        for s in socks:
            s.close()
    return None


def pc_adapter(local_ip):
    """Which PC adapter reaches the Switch: a PC on Wi-Fi would halve the result."""
    if sys.platform != "win32":
        return {}
    ip = str(ipaddress.ip_address(local_ip))
    cmd = (f"$i=(Get-NetIPAddress -IPAddress '{ip}').InterfaceIndex;"
           "Get-NetAdapter -InterfaceIndex $i | Select-Object LinkSpeed,PhysicalMediaType | ConvertTo-Json")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=20)
        return json.loads(out.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def connect_streams(ip, count):
    socks = []
    for _ in range(count):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 << 20)
        s.settimeout(5)
        s.connect((ip, DATA_PORT))
        socks.append(s)
    return socks


def run_threads(target, items):
    threads = [threading.Thread(target=target, args=(i,), daemon=True) for i in items]
    for t in threads:
        t.start()
    return threads


def tcp_down(ctl, streams, secs, buf):
    ctl.ask(f"TCPDOWN {streams} {secs} {buf}")
    socks = connect_streams(ctl.ip, streams)
    end = time.perf_counter() + secs + 1.5
    block = bytes(256 * 1024)

    def pump(s):
        try:
            while time.perf_counter() < end:
                s.sendall(block)
            s.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    threads = run_threads(pump, socks)
    result = ctl.reply(secs + 30)
    for t in threads:
        t.join(10)
    for s in socks:
        s.close()
    return result


def tcp_up(ctl, streams, secs, buf):
    ctl.ask(f"TCPUP {streams} {secs} {buf}")
    socks = connect_streams(ctl.ip, streams)
    totals = [0] * streams

    def drain(i):
        view = memoryview(bytearray(256 * 1024))
        try:
            while n := socks[i].recv_into(view):
                totals[i] += n
        except OSError:
            pass

    threads = run_threads(drain, range(streams))
    begin = time.perf_counter()
    while not sum(totals) and time.perf_counter() - begin < 5:
        time.sleep(0.001)
    marks = [(time.perf_counter(), sum(totals))]
    while any(t.is_alive() for t in threads) and time.perf_counter() - begin < secs + 10:
        time.sleep(0.5)
        marks.append((time.perf_counter(), sum(totals)))
    result = ctl.reply(secs + 30)
    for s in socks:
        s.close()
    rates = [round((b1 - b0) * 8e-6 / (t1 - t0), 1) for (t0, b0), (t1, b1) in zip(marks, marks[1:])]
    # Drop the ramp-up second and the last, partial interval.
    good = marks[2:-1]
    if len(good) < 2:
        raise RuntimeError("upload ended too early")
    result["switch_side_mbps"] = result.pop("mbps")
    result["mbps"] = round((good[-1][1] - good[0][1]) * 8e-6 / (good[-1][0] - good[0][0]), 1)
    result["samples"] = rates
    return result


def udp_down(ctl, rate, secs, batch=1):
    """Send numbered packets at a fixed rate and see how many arrive."""
    ctl.ask(f"UDPDOWN {secs} {batch}")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 << 20)
    s.connect((ctl.ip, DATA_PORT))
    burst = min(40, max(4, rate // 20))
    try:  # Windows can split one big send into many packets, which is needed for high rates
        s.setsockopt(socket.IPPROTO_UDP, 2, DGRAM)
        offload = sys.platform == "win32"
    except OSError:
        offload = False
    data = bytearray(burst * DGRAM)
    view = memoryview(data)
    interval = burst * DGRAM * 8 / (rate * 1e6)
    sent = errors = 0
    start = time.perf_counter()
    due = start
    while (now := time.perf_counter()) - start < secs:
        if now < due:
            if due - now > 0.002:
                time.sleep(due - now - 0.001)
            continue
        if now - due > 0.05:
            due = now  # fell behind: don't burst to catch up
        for i in range(burst):
            struct.pack_into("!I", data, i * DGRAM, sent + i)
        try:
            if offload:
                s.send(view)
            else:
                for i in range(burst):
                    s.send(view[i * DGRAM:(i + 1) * DGRAM])
            sent += burst
        except OSError:
            errors += 1
        due += interval
    took = time.perf_counter() - start
    s.close()
    result = ctl.ask(f"SENT {sent}")
    result.update(target_mbps=rate, sent_mbps=round(sent * DGRAM * 8e-6 / took, 1), sent=sent, pc_send_errors=errors,
                  loss_pct=round(100 * (1 - result["packets"] / sent), 1) if sent else None)
    return result


def udp_up(ctl, secs):
    ctl.ask(f"UDPUP {secs}")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 << 20)
    s.connect((ctl.ip, DATA_PORT))
    s.settimeout(0.5)
    buf = bytearray(2048)
    total = first = last = 0
    for _ in range(10):
        s.send(b"HELLO")
        try:
            total = s.recv_into(buf)
            first = last = time.perf_counter()
            break
        except OSError:
            pass
    while total:
        try:
            total += s.recv_into(buf)
            last = time.perf_counter()
        except OSError:
            break
    s.close()
    result = ctl.reply(secs + 20)
    result["mbps"] = round(total * 8e-6 / (last - first), 1) if last > first else 0
    return result


def ping(ctl, count, gap):
    ctl.ask("ECHO")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect((ctl.ip, DATA_PORT))
    s.settimeout(1)
    times = []
    for i in range(count):
        t = time.perf_counter()
        s.send(struct.pack("!I", i))
        try:
            while struct.unpack("!I", s.recv(64)[:4])[0] != i:
                pass
            times.append((time.perf_counter() - t) * 1000)
        except OSError:
            pass
        time.sleep(gap)
    s.close()
    ctl.ask("DONE")
    if not times:
        return {"lost": count}
    times.sort()
    return {"median_ms": round(statistics.median(times), 2), "p95_ms": round(times[int(len(times) * 0.95) - 1], 2),
            "max_ms": round(times[-1], 2), "lost": count - len(times)}


def packed(before, after, way):
    """Average packets per A-MPDU in one direction between two LINK replies. 0 if there were no A-MPDUs, None if the
    counters are missing or were reset."""
    keys = (f"{way}ampdu", f"{way}mpdu")
    if any(k not in before or k not in after for k in keys):
        return None
    ampdus, mpdus = ((after[k] - before[k]) % 2 ** 32 for k in keys)  # the chip's counters are 32 bit and wrap
    if max(ampdus, mpdus) >= 2 ** 31:  # went backwards: the chip started counting again
        return None
    return mpdus / ampdus if ampdus else 0


def main_way(name):
    return "tx" if "_up" in name else "rx"  # the direction the data goes, seen from the Switch


def packed_note(name, per):
    """per: {"tx": packets per A-MPDU, "rx": ...}, as packed() gives them."""
    if per.get(main_way(name)) is None:
        return ""
    if not per[main_way(name)]:
        return "not packed"
    return "packed " + " / ".join(f"{per[way]:.1f} {way}" if per.get(way) else f"- {way}" for way in ("tx", "rx"))


def middle(runs, key):
    """The run with the median of `key`; of an even number, the lower of the two middle ones."""
    good = sorted((r for r in runs if key in r), key=lambda r: r[key])
    return good[(len(good) - 1) // 2] if good else None


def median_run(runs):
    return middle(runs, "mbps") or middle(runs, "median_ms") or runs[-1]


def stalls(result):
    """Half-second samples far below the rest. The first and the last are ramp-up and a part of an interval."""
    samples = result.get("samples", [])[1:-1]
    if not samples:
        return 0
    low = max(statistics.median(samples), result.get("mbps", 0)) / 4
    return sum(x < low for x in samples)


def summary(rounds):
    """One line per test over all rounds, then the tests whose speed dropped now and then."""
    lines, stalled = ["Summary, median of the rounds (lowest to highest):"], []
    for name in dict.fromkeys(n for tests in rounds for n in tests):
        runs = [tests[name] for tests in rounds if name in tests]
        mid = median_run(runs)
        if "mbps" in mid:
            good = [r for r in runs if "mbps" in r]
            speeds = [r["mbps"] for r in good]
            text = f"{mid['mbps']:.1f} Mbit/s  ({min(speeds):.1f} to {max(speeds):.1f})"
            per = {}
            for way in ("tx", "rx"):
                values = [r["packed"][way] for r in good if r.get("packed", {}).get(way) is not None]
                per[way] = statistics.median(values) if values else None
            note = packed_note(name, per)
            text += f"  {note}" if note else ""
        elif "median_ms" in mid:
            good = [r for r in runs if "median_ms" in r]
            text = (f"{mid['median_ms']} ms median, worst p95 {max(r['p95_ms'] for r in good)} ms, "
                    f"worst {max(r['max_ms'] for r in good)} ms, {sum(r['lost'] for r in runs if 'lost' in r)} lost")
        else:
            good, text = [], mid.get("error", "no replies")
        if good and len(good) < len(runs):
            text += f"  [{len(runs) - len(good)} of {len(runs)} runs failed]"
        lines.append(f"  {name:<27}{text}")
        found = [f"{stalls(t[name])} in round {i}" for i, t in enumerate(rounds, 1) if name in t and stalls(t[name])]
        if found:
            stalled.append(f"  {name:<27}{', '.join(found)}")
    if stalled:
        lines += ["Stalls (half-second samples below a quarter of the run's median):", *stalled]
    return lines


def link_note(link, packing=""):
    """The measured width and link rates, for the end of a result line."""
    if "mhz" not in link:
        return ""
    rates = [f"{name} {link[key]:.1f}" for name, key in (("tx", "tx_mbps"), ("rx", "rx_mbps")) if key in link]
    rates = f", {', '.join(rates)} Mbit/s" if rates else ""
    rates += f", {packing}" if packing else ""
    return f"  [{link['mhz']} MHz{rates}]"


def rate_line(tests, first):
    """Compares the best throughput with the link rate seen right after that test."""
    speeds = [(r["mbps"], name, r.get("link", first)) for name, r in tests.items() if r.get("mbps")]
    if not speeds:
        return None
    best, name, link = max(speeds, key=lambda s: s[0])
    # An upload is what the Switch sends, a download what it receives.
    way, key = ("sending", "tx_mbps") if "_up" in name else ("receiving", "rx_mbps")
    rate = link.get(key)
    if not rate:
        return None
    share = best / rate
    if share > 0.6:
        meaning = "that is near it, so the radio looks like the limit"
    elif share < 0.4:
        meaning = "that is far below it, so something after the radio looks like the limit"
    else:
        meaning = "it is unclear from this whether the radio is the limit"
    return f"Best {best:.1f} Mbit/s ({name}) against a {rate:.1f} Mbit/s {way} link rate: {meaning}."


def verdict(res):
    """Only claims the numbers can support."""
    t = res["tests"]
    val = lambda k: t.get(k, {}).get("mbps") or 0
    tcp = max(val(k) for k in ("tcp_down_1", "tcp_down_4", "tcp_down_1_default_buffer"))
    udp = max([val(k) for k in t if k.startswith("udp_down")] or [0])
    best = max(tcp, udp, val("tcp_up_1"), val("tcp_up_4"), val("udp_up"))
    lines = []
    if res["link"].get("channel"):
        lines.append(f"Channel {res['link']['channel']}, signal {res['link'].get('rssi')} dBm.")
    if "mhz" in res["link"]:
        widths = {res["link"]["mhz"]} | {r["link"]["mhz"] for r in t.values() if "mhz" in r.get("link", {})}
        seen = " and ".join(str(w) for w in sorted(widths))
        lines.append(f"Link width reported by the Switch: {seen} MHz.")
        compared = rate_line(t, res["link"])
        if compared:
            lines.append(compared)
    elif res["link"].get("type") == "wifi":
        if best > 400:
            lines.append("Faster than a 40 MHz channel allows, so the link must be 80 MHz wide.")
        elif best > 173.3:
            lines.append("Faster than a 20 MHz channel allows, so the link is at least 40 MHz wide.")
        else:
            lines.append("Within 20 MHz limits, which doesn't prove 20 MHz: check the width on the router.")
    if udp and udp < tcp * 0.85:
        lines.append("UDP download is slower than TCP, so the UDP receive path is the limit there. Ignore those figures.")
    elif tcp and udp > tcp * 1.3:
        lines.append("UDP is much faster than TCP: the network stack, not the radio, looks like the limit.")
    elif tcp and udp and udp <= tcp * 1.15:
        lines.append("UDP and TCP are close: compare with a wired run to separate the radio from the stack.")
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ip", nargs="?", help="address shown on the Switch")
    ap.add_argument("--label", default="run", help="what this run is, e.g. ch36-80mhz or docked-lan")
    ap.add_argument("--secs", type=int, default=6, help="seconds per TCP test (default 6)")
    ap.add_argument("--runs", type=int, default=3, help="rounds of all tests, 1 to 10 (default 3)")
    ap.add_argument("--out", type=Path, default=RESULTS, help="results folder")
    args = ap.parse_args()
    if not 4 <= args.secs <= 60:
        ap.error("--secs must be 4 to 60")
    if not 1 <= args.runs <= 10:
        ap.error("--runs must be 1 to 10")
    ip = args.ip or discover()
    if not ip:
        sys.exit("Switch not found. Is the app open? Try again with the address it shows.")

    try:
        ctl = Control(ip)
        hello = ctl.ask("HELLO")
        if hello.get("protocol") != 2:
            sys.exit("The app on the Switch is a different version. Copy the current nxwlan-probe.nro over.")
    except (OSError, ValueError) as e:
        sys.exit(f"Could not talk to the Switch: {e}")
    res = {"label": args.label, "time": datetime.now().isoformat(timespec="seconds"), "probe": hello,
           "pc_adapter": pc_adapter(ctl.sock.getsockname()[0]), "link": ctl.ask("LINK"), "tests": {}}
    n = ctl.ask("REPORT")["length"]
    report = ctl.file.read(n)
    media = str(res["pc_adapter"].get("PhysicalMediaType", ""))
    print(f"Connected. Switch link: {res['link']['type']}. PC: {media or 'unknown'} {res['pc_adapter'].get('LinkSpeed', '')}")
    res["security"] = res["link"].get("security", "unknown")  # as the chip says; older apps don't send it
    if res["security"] != "unknown":
        print(f"Security: {res['security']} (from the Wi-Fi chip)")
    if "802.11" in media:
        print("WARNING: this PC is reaching the Switch over Wi-Fi, which will lower the results. Use a cable.")

    big = 4 << 20
    tcp = args.secs + 1  # seconds each takes, for the estimate
    tests = [
        ("ping_fast", 2, lambda: ping(ctl, 100, 0.02)),
        ("ping_idle", 4, lambda: ping(ctl, 12, 0.3)),
        ("tcp_down_1_default_buffer", tcp, lambda: tcp_down(ctl, 1, args.secs, 0)),
        ("tcp_down_1", tcp, lambda: tcp_down(ctl, 1, args.secs, big)),
        ("tcp_down_4", tcp, lambda: tcp_down(ctl, 4, args.secs, big)),
        ("tcp_up_1", tcp, lambda: tcp_up(ctl, 1, args.secs, big)),
        ("tcp_up_4", tcp, lambda: tcp_up(ctl, 4, args.secs, big)),
        *[(f"udp_down_{r}", 3, lambda r=r: udp_down(ctl, r, 3)) for r in (100, 200, 400)],
        ("udp_down_100_unbatched", 3, lambda: udp_down(ctl, 100, 3, batch=0)),
        ("udp_up", 3, lambda: udp_up(ctl, 3)),
    ]
    total = args.runs * sum(secs + 1 for _, secs, _ in tests)  # and the pause after each
    print(f"{len(tests)} tests, {args.runs} round{'s' if args.runs > 1 else ''}: about {total // 60} min {total % 60} s.")

    res["runs"], res["rounds"] = args.runs, []
    last = res["link"]  # the latest LINK reply: the counters before the next test
    completed, stopped = 0, False
    for number in range(1, args.runs + 1):
        if args.runs > 1:
            print(f"Round {number} of {args.runs}")
        done = {}
        res["rounds"].append(done)
        for name, _, fn in tests:
            print(f"  {name:<27}", end="", flush=True)
            try:
                r = fn()
            except RuntimeError as e:
                r = {"error": str(e)}
            except (OSError, ValueError, KeyboardInterrupt) as e:
                e = "Ctrl-C" if isinstance(e, KeyboardInterrupt) else e
                done[name] = {"error": str(e)}
                print(f"stopped: {e}")
                stopped = True
                break
            done[name] = r
            lost, packing = None, ""
            if "mhz" in res["link"] and "mbps" in r:  # the control connection is idle now
                try:
                    r["link"] = ctl.ask("LINK")
                except RuntimeError:
                    pass
                except (OSError, ValueError) as e:
                    lost = e
                now = r.get("link", {})
                per = {way: packed(last, now, way) for way in ("tx", "rx")}
                if r["mbps"] > 0 and per[main_way(name)] is not None:
                    r["packed"] = per
                    packing = packed_note(name, per)
                last = now
            if "error" in r:
                print(r["error"])
            elif "median_ms" in r:
                print(f"{r['median_ms']} ms median, {r['max_ms']} ms worst, {r['lost']} lost")
            elif "mbps" in r:
                extra = f"  (sent {r['sent_mbps']}, {r['loss_pct']}% lost)" if "loss_pct" in r else ""
                print(f"{r['mbps']:.1f} Mbit/s{extra}{link_note(r.get('link', {}), packing)}")
            else:
                print("no replies")
            if lost:
                print(f"  stopped: {lost}")
                stopped = True
                break
            time.sleep(1)  # let queued packets drain so they don't count in the next test
        if stopped:
            break
        completed = number
    if not stopped:
        try:
            res["link_after"] = ctl.ask("LINK")
        except (OSError, ValueError, RuntimeError) as e:  # keep the results
            print(f"  no link state after the tests: {e}")
    res["rounds_completed"] = completed
    for name, _, _ in tests:
        runs = [done[name] for done in res["rounds"] if name in done]
        if runs:
            res["tests"][name] = median_run(runs)
    if stopped and args.runs > 1:
        print(f"Completed {completed} of {args.runs} rounds. What there is will be saved.")
    if args.runs > 1:
        print("\n".join(summary(res["rounds"])))
    res["notes"] = verdict(res)
    for line in res["notes"]:
        print("-", line)

    args.out.mkdir(parents=True, exist_ok=True)
    label = re.sub(r"[^\w.-]+", "_", args.label)
    base = args.out / f"{datetime.now():%Y%m%d-%H%M%S}-{label}"
    base.with_name(base.name + ".json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    base.with_name(base.name + "-report.txt").write_bytes(report)
    print(f"Saved {base}.json")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Stopped.")
