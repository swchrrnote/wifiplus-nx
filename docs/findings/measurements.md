# Measurements

## 2026-12-27: channel 36 against 100, probe 0.4.0

Same console, PC on a cable, router on Auto 20/40/80. Radio setting 1/1/0 every time. Figures in Mbit/s.

| Test | Channel 100 | Channel 36, run 1 | Channel 36, run 2 |
|---|---|---|---|
| Download, 1 connection, 1 MiB | 116 | 103 | 92 |
| Download, 4 connections, 1 MiB | 120 | 106 | 98 |
| Upload, 1 connection | 137 | 35 | 102 |
| Upload, 4 connections | 136 | 68 | 111 |
| Upload, UDP | 136 | 57 | 68 |

- **Channel 36 is not faster, and nothing passed 173 Mbit/s.** So radar rules on channel 100 are not what holds the
  speed back. (Medium: channel 36 was busy)
- **Interference on 36 is likely.** The scan saw six networks on channel 40, inside the same 80 MHz block, the strongest
  at -39 dBm. Only one weak network (-90 dBm, on 116) was near channel 100. (Medium)
- This was the best and steadiest channel 100 run so far. Its download limit (120) is closer to the upload limit (136)
  than before.

## 2026-12-27: channel width, probe 0.2.0

Same console, channel 100, PC on a 1 Gbit/s cable. Only the router's 5 GHz width setting changed. Figures in Mbit/s.

| Test | Auto 20/40/80, run 1 | Auto 20/40/80, run 2 | 20 MHz only |
|---|---|---|---|
| Download, 1 connection, 64 KiB | 54 | 65 | 75 |
| Download, 1 connection, 1 MiB | 89 | 84 | 98 |
| Download, 4 connections, 1 MiB | 91 | 76 | 99 |
| Upload, 1 connection | 31 | 129 | 128 |
| Upload, 4 connections | 30 | 132 | 127 |
| Upload, UDP | 127 | 147 | 146 |

- **Forcing 20 MHz cost nothing.** Another device had linked at 1201 Mbit/s on this router's Auto setting, so 80 MHz was
  on offer. The Switch most likely uses **20 MHz** already. (Medium: the link rate itself was never seen)
- **UDP upload supports that:** 147 Mbit/s is 85% of the 173 Mbit/s a 20 MHz link can carry, about as high as real data
  gets. It was the same at both settings.
- **Download has a second limit.** It reached 76-99 while upload reached about 130 on the same link. Cause unknown:
  receive handling, CPU or the router.
- Run 1 had slow, unsteady TCP upload, which did not repeat. Treat it as a one-off.

## 2026-12-27: channel 100, probe 0.2.0

Same console and PC setup as the run below. Signal -30 to -51 dBm.

### Channels

**Horizon allows 32 channels: 1-13, 36-64 and 100-140, including 120, 124 and 128.** (High)

Channels 149-165 are not on the list, which explains why the hotspot on 149 did not show up.

### Speed

| Test | 64 KiB buffer (Mbit/s) | 1 MiB buffer (Mbit/s) |
|---|---|---|
| Download, 1 connection | 48 | **107** |
| Download, 4 connections | 93 (0.1.0) | 107 |

| Upload test | Mbit/s |
|---|---|
| 1 connection | 77, still rising at the end |
| 4 connections | 101 |
| UDP | 124 |

- **Buffer size matters:** 1 MiB more than doubled a single download. Horizon refused 4 MiB. (High)
- **There is a shared ceiling:** with large buffers, 1 and 4 connections give the same download speed, so buffers are no
  longer the limit. (High)
- **The ceiling fits a 20 MHz link:** 107-124 Mbit/s is typical for a 173 Mbit/s link rate. The CPU, the network stack or
  shared airtime with the PC could also play a part. (Medium)
- UDP download is still slower than TCP and can't be trusted. Receiving one packet per call was faster than batching
  (62 against 46 Mbit/s).

## 2026-12-26: channel 100, probe 0.1.0

OLED, HOS 20.3.0, Atmosphere 1.12.3, emuMMC, handheld, full memory, CPU 1020 MHz. The PC was on Wi-Fi too, on the same
channel, at a 1201 Mbit/s link rate.

### What it proves

- **Horizon already connects on channel 100.** The driver itself reported channel 100, at -27 dBm (very strong). (High)
- **The chip runs the known firmware on 20.3.0:** 7.35.252.108 (c216b7c), FWID 01-65333037, the same ID as in the image
  Bruno's driver uses. (High)
- **The factory country code is `U1`**, though the console region is Europe. (High)
- `force_enable_80mhz_support` and `wlan_regulatory_domain_by_user` are absent on 20.3.0, as expected: they start at
  21.0.0. (High)
- Build IDs: `wlan` `f5c497999bf5524e86c76576a890a3066cc79e6f`, `nifm` `523d2c6e08d9be4b512ad20aa5628b7bb06d73c2`.

- **A phone hotspot on channel 149 does not show up** on the Switch, though the PC joins it. (User observation, one
  hotspot)

### Speed

| Test | Mbit/s |
|---|---|
| Download, 1 connection | 37 and 47 |
| Download, 4 connections | 92 |
| Upload, 1 and 4 connections | 120 and 118 |
| Upload, UDP | 124 |

- **Upload** stops near 120 whatever the method, so something shared is the limit. That is typical for a 20 MHz link
  (173 Mbit/s link rate), but doesn't prove one. (Medium)
- **Download** is held back before the radio limit: 4 connections doubled the speed of 1. Buffers stayed at 64 KiB
  because Horizon did not apply the 4 MiB the app asked for. (Medium)
- **UDP download** (38-55 Mbit/s) was slower than TCP, so it measured the app or network stack, not the radio.
  Ignore it.
- The PC shares airtime with the Switch on channel 100. At 850 Mbit/s that costs roughly 10-15%, so it doesn't explain
  the low speeds, but a cable is still better.

### What went wrong

- `nifm` returned `0xf601` (session closed) for everything in the saved report. One of the app's experimental calls most
  likely made it hang up, and the second report then overwrote the first. The allowed-channel list was lost.
- Fixed in probe 0.2.0.

## Still needed

- A direct look at the channel width. A first [capture](../components/widthcheck.md) showed the router offering 80 MHz to
  the Switch, but missed the Switch's own messages and nearly all data packets.
- A connection on channel 120. It is allowed, but untested.
- A wired run, to measure the network stack without Wi-Fi.
