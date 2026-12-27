# probe

A homebrew app that records what Horizon reports about its Wi-Fi, and answers the [PC speed tool](speedtest.md).

**State:** 0.2.0 works on an OLED with HOS 20.3.0. The copy button added in 0.3.0 works too.

## What it does

At start it saves a report to `/switch/nxwlan-probe/report-<time>.txt`:

| Section | Contents |
|---|---|
| system | Horizon and Atmosphere version, model, emuMMC or sysMMC, app memory mode, dock state, CPU clock, region, factory country codes, `wlan_config` settings, build IDs of `wlan` and `nifm` |
| link | Connection type, channel, signal strength, security type, allowed channels, raw access-point and telemetry data |
| scan | Raw results of a normal network scan |

The report is saved once before the scan and again after it, so a failed scan doesn't lose the rest.

| Button | Action |
|---|---|
| X | Take a new report, in a new file |
| Y, then A | Deep probe |
| - | Copy modules |
| + | Exit |

## Deep probe

The deep probe opens Nintendo's `wlan` module directly (15.0.0+) and calls only commands named "Get", plus the two that create a session. It ran without a crash on
20.3.0. The normal report uses two of these calls, for channel and signal. Their formats are undocumented, so it could drop Wi-Fi or stop at an error screen. Each step is written to `deep-steps-<time>.txt` before the call, so a crash
shows its cause.

## Copy modules

Saves Nintendo's `wlan` and `nifm` modules from system storage to `/switch/nxwlan-probe/modules/` as encrypted `.nca`
files, for study on the PC. Nothing is written to system storage. The files are Nintendo's: never commit or share them.

`GetCommunicationSetting` is not called yet. [Reading the module](../findings/wlan_module.md) showed that it returns only
the radio profile, not a key.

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

- Horizon doesn't report channel width or link rate. Read those from the router.
- Channel is read only where the reply size matches the one seen on 20.3.0.
- From the Album, network buffers may be smaller. The report records which size was used.

## Source

| File | Role |
|---|---|
| `main.c` | Screen, buttons, start and exit |
| `report.c` | Reports and deep probe |
| `net.c` | Speed-test responder |
| `dump.c` | Module copy |
