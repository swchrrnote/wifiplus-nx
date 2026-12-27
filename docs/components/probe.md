# probe

A homebrew app that records what Horizon reports about its Wi-Fi, and answers the [PC speed tool](speedtest.md).

**State:** 0.2.0 works on an OLED with HOS 20.3.0. The copy button (0.3.0) and the radio profile (0.4.0)
work too. 0.5.0 adds the real width and link rates. It builds and its decoding was tested on the PC; nothing of it
has been tested on the console yet.

## What it does

At start it saves a report to `/switch/nxwlan-probe/report-<time>.txt`:

| Section | Contents |
|---|---|
| system | Horizon and Atmosphere version, model, emuMMC or sysMMC, app memory mode, dock state, CPU clock, region, factory country codes, `wlan_config` settings, build IDs of `wlan` and `nifm` |
| link | Connection type, channel, signal strength, radio profile ("setting"), security type, allowed channels, raw access-point and telemetry data, [width and rates](#width-and-rates) |
| scan | Raw results of a normal network scan |

The report is saved once before the scan and again after it, so a failed scan doesn't lose the rest.

| Button | Action |
|---|---|
| X | Take a new report, in a new file |
| Y, then A | Deep probe |
| - | Copy modules |
| + | Exit |

## Width and rates

Only with the diagnostic `wlan` build (`driver/diag.c`, `build/subsdk0-diag.elf`), on HOS 20.3.0, while connected to
a router. That build answers `wlan` command 120 with 6 pages. Stock `wlan` fails the command, and the report then
says these values need the diagnostic build.

| Value | Source |
|---|---|
| Width, centre channel | The chip's `chanspec` (Broadcom d11ac bits, as in Linux `brcmutil/d11.c`) |
| `bw_cap`, `vhtmode`, `nmode`, A-MPDU, A-MSDU, power save | Chip settings |
| Link rates, packets, failures, retries | The chip's `sta_info` record for the router, also saved as hex |

- The `sta_info` layout comes from Bruno St John's `ios-on-switch-lmao` (`SwitchWLANCoex.h`).
- A field is used only if the record's version has it and its length covers it.
- The hex is not masked like other raw dumps, which would damage the counters. The router address in it is zeroed.

## Deep probe

The deep probe opens Nintendo's `wlan` module directly (15.0.0+) and calls only commands named "Get", plus the two
that create a session. It ran without a crash on 20.3.0. The normal report uses three of these calls, for channel,
signal and radio profile, and command 120 for [width and rates](#width-and-rates). Their formats are undocumented, so
it could drop Wi-Fi or stop at an error screen. Each step is written to `deep-steps-<time>.txt` before the call, so a
crash shows its cause.

## Copy modules

Saves Nintendo's `wlan` and `nifm` modules from system storage to `/switch/nxwlan-probe/modules/` as encrypted `.nca`
files, for study on the PC. Nothing is written to system storage. The files are Nintendo's: never commit or share them.

## Undocumented replies

- **Shape:** a wrong guess can make `nifm` close the session (`0xf601`), so each such call gets its own session.
- **Size:** buffers are filled with `0xA5` first. The written part, and the sizes in the reply header, show how large the
  real structure is.
- **Raw dumps:** unknown data is saved as hex to be decoded later on the PC.

## Safety and privacy

- It calls no function that changes a setting. It does ask Horizon to connect and to scan, as any app or the settings
  screen does.
- The saved network profile contains the Wi-Fi password. Only the security type and MTU are recorded, and the copy in
  memory is wiped.
- The current network name, and any run of four or more readable characters, is replaced with `x` in raw dumps.
- Router hardware addresses are masked only in the `wlan` connection status, where their position is known.
- While open, it accepts one PC at a time on port 52420 with no password. Test traffic goes only to that PC.

## Known limits

- Stock Horizon doesn't report channel width or link rate. Without the diagnostic build, read those from the router.
- Channel is read only where the reply size matches the one seen on 20.3.0.
- From the Album, network buffers may be smaller. The report records which size was used.

## Source

| File | Role |
|---|---|
| `main.c` | Screen, buttons, start and exit |
| `report.c` | Reports and deep probe |
| `wifi.c` | Decodes the width and rate pages. No libnx, so it can run off the console |
| `net.c` | Speed-test responder |
| `dump.c` | Module copy |
