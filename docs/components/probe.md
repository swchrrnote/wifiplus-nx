# probe

A homebrew app that records what Horizon reports about its Wi-Fi, and answers the [PC speed tool](speedtest.md).

**State:** 0.2.0 works on an OLED with HOS 20.3.0. The copy button (0.3.0) and the radio profile (0.4.0)
work too. 0.5.0 adds the real width and link rates, 0.6.0 the WPA3 check. Both
[work on an OLED](../findings/console_tests.md) with the diagnostic build. 0.7.0 adds the A-MPDU counters, tested off
the console only.

## What it does

At start it saves a report to `/switch/nxwlan-probe/report-<time>.txt`:

| Section | Contents |
|---|---|
| system | Horizon and Atmosphere version, model, emuMMC or sysMMC, app memory mode, dock state, CPU clock, region, factory country codes, `wlan_config` settings, build IDs of `wlan` and `nifm` |
| link | Connection type, channel, signal strength, radio profile ("setting"), security type, allowed channels, raw access-point and telemetry data, [width and rates](#width-and-rates), [WPA3 or not](#wpa3-or-not), [packet aggregation](#packet-aggregation) |
| scan | Raw results of a normal network scan |

The report is saved once before the scan and again after it, so a failed scan doesn't lose the rest.

| Button | Action |
|---|---|
| X | Take a new report, in a new file |
| Y, then A | Deep probe |
| R, then A | Copy the chip ROM (ROM reader build only) |
| - | Copy modules |
| + | Exit |

## Width and rates

Only with the diagnostic `wlan` build (`driver/diag.c`, `build/subsdk0-diag.elf`), on HOS 20.3.0, while connected to
a router. That build answers `wlan` command 120 with 19 pages (the app still reads the 6, 7, 8 and 15 of older builds). Stock
`wlan` fails the command, and the report then says these values need the diagnostic build.

| Value | Source |
|---|---|
| Width, centre channel | The chip's `chanspec` (Broadcom d11ac bits, as in Linux `brcmutil/d11.c`) |
| `bw_cap`, `vhtmode`, `nmode`, A-MPDU, A-MSDU, power save | Chip settings |
| Link rates, packets, failures, retries | The chip's `sta_info` record for the router, also saved as hex |

- The `sta_info` layout comes from Bruno St John's `ios-on-switch-lmao` (`SwitchWLANCoex.h`).
- A field is used only if the record's version has it and its length covers it.
- The hex is not masked like other raw dumps, which would damage the counters. The router address in it is zeroed.

## WPA3 or not

Horizon shows a WPA3 network as WPA2, and will go on doing so. With the diagnostic build, the app asks the Wi-Fi chip
instead, and shows the answer at start, after X, in the report and in the LINK reply (`security`):

| Line | Meaning |
|---|---|
| `Security: WPA3 (confirmed by the Wi-Fi chip)` | The chip ran the WPA3 (SAE) handshake and installed its keys. `H2E` is added for the newer variant |
| `Security: not WPA3, ...` | The chip's WPA3 code holds no keys. From `wpa_auth`: WPA2, WPA, or open or WEP |
| `Security: unknown (...)` | Stock or normal `wlan`, no connection, or values that don't fit together. The reason is in brackets |

Update the app and the diagnostic build together. An older app can't read the answer of a newer build.

- WPA3 needs `keyed` 1 and method SAE in the chip's status. `keyed` is set only when the key exchange after SAE is
  complete. It is cleared by each new password, when the radio goes down, and before any other network is joined, which
  our driver asks for. A lost link alone does not clear it, but the report is only answered while connected.
- Confidence: High, from the source, the emulator and [a console](../findings/console_tests.md). If the chip refused the request to
  clear before a later WPA2 join, the old answer would stay. `wpa_auth` doesn't reveal that: the chip reports `0x80` for
  both, as a console showed.
- `wpa_auth` reads as WPA2 on a WPA3 connection too, so it says nothing there. Its bit names are Broadcom's, as in
  Linux `brcmfmac` (Medium). The report also lists the handshake counters.

## Packet aggregation

An A-MPDU is one radio transmission that carries several packets (MPDUs). Without it, speed falls far below the link
rate. The report lists the chip's counters and packets per A-MPDU for sending and receiving, counted since the chip
started. The LINK reply has `txampdu`, `txmpdu`, `rxampdu` and `rxmpdu`, and [speedtest](speedtest.md) uses the
difference during each test. A value the chip doesn't give is `unknown`. See the
[diagnostic build](../../driver/README.md) for where they come from and what is untested.

The report also decodes the block ack frames the router sent and the chip code decrypted: ADDBA request, ADDBA response
with its status, and DELBA with sender, TID and reason, each with the time since the first one. The time is the low half
of the chip's timer, so it wraps after about 71 minutes.

## Chip ROM copy

Only with the ROM reader `wlan` build (`build/subsdk0-rom.elf`, see [the driver](../../driver/README.md)), from 0.9.0.
That build gives no link values. Connect to Wi-Fi, start the app, and when it says so press R, then A. B cancels.

- The copy goes to `/switch/nxwlan-probe/chip-rom-<time>.bin`, written in 16 KiB steps and flushed each time, so a
  crash keeps what was read. An existing file is never overwritten.
- `chip-rom-<time>.txt` records the bytes read, their SHA-256 and whether a second read gave the same. B skips the
  second read.
- The driver hands out 36 bytes per call, 18,205 calls in all. How long that takes is untested (a guess: under a
  minute per read).
- If the chip does not give a part, the app stops after five tries. Turn airplane mode on and off to start from 0.
- The file is Cypress's code, for your own study: never share or commit it.

Tested off the console only.

## Deep probe

The deep probe opens Nintendo's `wlan` module directly (15.0.0+) and calls only commands named "Get", plus the two
that create a session. It ran without a crash on 20.3.0. The normal report uses three of these calls, for channel,
signal and radio profile, and command 120 for [width and rates](#width-and-rates) and [WPA3](#wpa3-or-not). Their formats are undocumented, so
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
| `wifi.c` | Decodes the pages of command 120. No libnx, so it can run off the console |
| `rompage.c`, `romdump.c` | ROM copy: puts the pages in order (no libnx), and writes the file |
| `net.c` | Speed-test responder |
| `dump.c` | Module copy |
