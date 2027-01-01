# Console tests

What our builds did on a real console. OLED, HOS 20.3.0, Atmosphere 1.12.3, emuMMC, unless a test says otherwise.

## 2027-01-01: channel IPS file on HOS 23.6.0

The [IPS file with channels 149-165](../components/ips_patch.md) for 23.6.0, without our loader. The user reports that it works
fine. It is the first of our patches to run on 23.6.0, and the first of our IPS files to run at all.

Not recorded: which channel, what kind of network, the speed, and sleep. Whether 80 MHz is on by itself in 23.6.0 is still open.

## 2026-12-27: decrypted messages on WPA3

The build with [`chip/pmf.c`](../components/wpa3_chip.md#protected-management-frames), 80 MHz, WPA3 only, medians of 3 rounds.

| After the speed test | Result |
|---|---|
| Encrypted management messages | 1,296 |
| Decrypted by our chip code | **1,296** |
| Wrong signature, repeated, or not handled | 0, 0, 0 |
| Dropped by the firmware | 0 |

| Speed in Mbit/s | Before | With decryption |
|---|---|---|
| Download, 1 / 4 connections | 33 / 36 | 38 / 41 |
| Upload, 1 / 4 connections | 35 / 37 | 36 / 35 |
| Upload, UDP | 50 | 50 |

- **Decryption works on real hardware.** (High)
- **WPA3 is still slow.** The small differences are within what rounds vary by.
- The first four messages alternate between 59 and 56 bytes. 56 is the size of a request to **stop** packing. Before, the
  first four were all requests to start. So the router now gets a reaction, but packing doesn't last. (Medium: only sizes were
  recorded, not the content)

## 2026-12-27: dropped messages on WPA3

Build with the chip's receive counter, WPA3 only, 80 MHz, channel 100.

| Value after a speed test | Result |
|---|---|
| Encrypted management messages received | 50, all of the "action" kind |
| Dropped by the firmware | 50 |
| Decrypted by the hardware | None |
| Length of the first four | 59 bytes each, the size of a request to start packing |

This is [why WPA3 is slow](speed.md). (High)

## 2026-12-27: 80 MHz, WPA2 against WPA3

Three rounds each, median with the range, in Mbit/s. Channel 100, -34 dBm, same link rates in both.

| Test | WPA2 | WPA3 |
|---|---|---|
| Download, 1 connection, 64 KiB buffer | 121 (118-123) | 33 (33-36) |
| Download, 1 connection, 1 MiB buffer | **234** (233-237) | 35 (34-37) |
| Download, 4 connections | 218 (197-235) | 37 (35-38) |
| Upload, 1 connection | **273** (269-291) | 31 (29-31) |
| Upload, 4 connections | 269 (253-279) | 29 (28-30) |
| Upload, UDP | 134 | 49 |
| Idle ping, middle and worst | 2 ms, 4 ms | 2 ms, **207 ms** |

- **WPA3 is about 7 times slower, every time,** with no failed or repeated packets reported. (High)
- UDP upload on WPA3 is about 4,100 packets a second, or 0.24 ms for each. That is what a packet sent on its own takes with all
  its waiting and confirmation. (Medium: it fits missing aggregation, but doesn't prove it)
- The worst pings are one or two beacon intervals of 102 ms, so power saving probably plays a part too. (Low)
- The chip refuses `dump ampdu` with -23, so its counters can't be read that way.

## 2026-12-27: 80 MHz

The diagnostic build plus `--80mhz`. Same console, router, channel 100 and cabled PC as below. One run each, in Mbit/s.

| Test | 20 MHz, WPA2 | **80 MHz, WPA2** | 80 MHz, WPA3 |
|---|---|---|---|
| Width and `bw_cap` from the chip | 20 MHz, 1 | **80 MHz, 7** | 80 MHz, 7 |
| Link rate, sending / receiving | 173 / 173 | 585-867 / 390-433 | 585-867 / 520-650 |
| Download, 1 connection, 64 KiB buffer | 80-84 | 108 | 32 |
| Download, 1 connection, 1 MiB buffer | 106-116 | **204** | 30 |
| Download, 4 connections | 101-117 | 176, with dropouts | 36 |
| Upload, 1 connection | 136-137 | **290** | 34 |
| Upload, 4 connections | 136 | 263 | 37 |
| Upload, UDP | 145-146 | 130 | 50 |
| Idle ping, 95% below | 2 ms | 2 ms | **104 ms** |

- **The fix works:** the chip links at 80 MHz, and TCP is about twice as fast. (High)
- **WPA3 is slow at 80 MHz,** although the link rate is just as high. WPA3 at 20 MHz wasn't measured, so it may have been slow
  before too. The cause is open. (High for the measurement)
- Download with 4 connections stalled for about a second near the start. Not explained yet.
- Still open: a long download, sleep and wake at 80 MHz.

## 2026-12-27: diagnostic build

Includes channels 149-165. Channel 100, router on Auto up to 80 MHz, PC on a cable, handheld, CPU 1020 MHz.

| Test | Result |
|---|---|
| Router on WPA2 and WPA3 | The chip says: not WPA3, WPA2 |
| Router on WPA3 only | **The chip says: WPA3, with H2E** |
| Link | **20 MHz**, 173.3 Mbit/s both ways, no failed or repeated packets |
| `bw_cap` for 5 GHz | 1, so only 20 MHz is allowed |

| Speed in Mbit/s | Controllers on | Controllers off |
|---|---|---|
| Download, 1 connection, 64 KiB buffer | 84 | 80 |
| Download, 1 connection, 1 MiB buffer | 106 | 116 |
| Download, 4 connections | 101 | 117 |
| Upload, 1 and 4 connections | 136, 136 | 137, 136 |
| Upload, UDP | 145 | 146 |

- **WPA3 is proven** by the chip's own report, and so is H2E. (High)
- **The 20 MHz link is the speed limit,** and its cause is a [fault in `wlan`](speed.md). (High)
- `wpa_auth` reads as `0x80` on a WPA2 connection too, although `wlan` sets `0xc0`. So it can't help to tell WPA2 from WPA3.

## 2026-12-27: channels 149-165

The build with `--channels-149`, on a console with factory code `U1`.

| Test | Result |
|---|---|
| Home network on channel 100, WPA2 | Works as before |
| Allowed channels | 37: the earlier 32 plus 149, 153, 157, 161 and 165 |
| Phone hotspot on channel 149, WPA2 | **Shown in the list, and connects.** The probe confirms channel 149 |
| Speed tests in the Switch's browser, over the hotspot | 38.8 Mbit/s (librespeed.org) and 40 (fast.com), 36 ms idle latency. A PC on the same hotspot got 250 (fast.com) |

- **The country profile was the only thing hiding these channels.** The same hotspot was invisible before. (High)
- The build ID list shows two modules in `wlan`: Nintendo's and ours.
- **The phone wasn't the limit, the Switch was.** Its browser also adds its own: with the default 64 KiB receive buffer, one
  download can carry at most about 15 Mbit/s at 36 ms. On the home network, one connection with that buffer
  [reached 37-47 Mbit/s](measurements.md), and larger buffers more than doubled it. So this says nothing about the channel
  width. (Medium: the browser's buffer size wasn't checked)
- Still open: 153-165, sleep on these channels, and the real transmit power.

**WPA3 only on the same hotspot, channel 149:** connects, at the second try.

- **H2E works.** The phone announces this newer WPA3 login, which our driver then uses. A PC next to it saw the
  announcement: WPA3 only, element 244 with value `0x20`. (High for the announcement and the connection.
  That H2E is used was seen later on the home network, in the chip's own report)
- **The first try failed with 2110-2100.** `nifm` gives that code if a join is refused before association with a status it has
  no name for. A failed WPA3 login gives 2110-2101, and a wrong password 2110-2201, so the phone most likely refused the
  step after the login. The status itself isn't shown. Entering the password again worked. (Medium)

## 2026-12-27: WPA3 build, first run

`main` and `subsdk0` without options, loaded by our loader from its own hekate entry.

| Test | Result |
|---|---|
| Boot to the home screen | Normal |
| `status.txt` | `active`: our files were loaded |
| Router offering WPA2 and WPA3 | Connects, shown as WPA2 |
| Sleep for 1 minute | Wi-Fi works after waking up |
| Flight mode on and off | Reconnects by itself |
| **Router set to WPA3 only** | **Connects**, shown as WPA2 as designed |
| Sleep on WPA3 | Fine after waking up |
| Join by hand, name and "WPA2-PSK" typed in | Connects to the WPA3-only network |
| Wrong password on WPA3 | Error 2110-2201, which says that the password may be wrong |
| Router back to WPA2 and WPA3 | Connects again |

- **WPA3 works.** A laptop on the same router reported WPA3-Personal at the time. (High)
- **2110-2201** is the error that a wrong WPA2 password gives, so the message fits.
- The same settings also work for a network that doesn't show its name.

Still open:

- What made the phone refuse the first WPA3 try, if it happens again.
- The original driver on the same WPA3-only network. It should fail, which would complete the proof.
- Local play, sleep for longer than a minute, and other routers.
- Why WPA3 is slow.
