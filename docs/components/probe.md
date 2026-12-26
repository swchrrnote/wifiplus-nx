# probe

A homebrew app that records what Horizon reports about its Wi-Fi, and answers the [PC speed tool](speedtest.md).

**State:** builds without warnings. Not yet run on a console.

## What it does

At start it saves a report to `/switch/nxwlan-probe/report-<time>.txt`:

| Section | Contents |
|---|---|
| system | Horizon and Atmosphere version, model, emuMMC or sysMMC, app memory mode, dock state, CPU clock, region, factory country codes, `wlan_config` settings, build IDs of `wlan` and `nifm` |
| link | Connection type, signal bars, security type, allowed channels, raw access-point and telemetry data |
| scan | Raw results of a normal network scan |

The report is saved once before the scan and again after it, so a failed scan doesn't lose the rest.

| Button | Action |
|---|---|
| X | Take a new report, in a new file |
| Y, then A | Deep probe |
| + | Exit |

## Deep probe

The normal report only asks `nifm`, the service apps use. The deep probe opens Nintendo's `wlan` module directly
(15.0.0+) and calls only commands named "Get", plus the two that create a session. Their formats are undocumented, so it
could drop Wi-Fi or stop at an error screen. Each step is written to `deep-steps-<time>.txt` before the call, so a crash
shows its cause.

`GetCommunicationSetting` is skipped on purpose: its reply might hold an encryption key.

## Undocumented replies

- **Shape:** if a command's guessed shape is wrong, the service should reject the call with an error code.
- **Size:** buffers are filled with `0xA5` first. The written part, and the sizes in the reply header, show how large the
  real structure is.
- **Raw dumps:** unknown data is saved as hex to be decoded later on the PC.

## Safety and privacy

- It calls no function that changes a setting. It does ask Horizon to connect and to scan, as any app or the settings
  screen does.
- The saved network profile contains the Wi-Fi password. Only the security type and MTU are recorded, and the copy in
  memory is wiped.
- The current network name, and any run of four or more readable characters, is replaced with `x` in raw dumps.
- Router hardware addresses are **not** masked, because their position in the data is unknown.
- While open, it accepts one PC at a time on port 52420 with no password. Test traffic goes only to that PC.

## Known limits

- Horizon doesn't report channel width or link rate. Read those from the router.
- Signal strength in dBm is only read before 15.0.0, where the `wlan:inf` service still exists.
- From the Album, network buffers may be smaller. The report records which size was used.

## Source

| File | Role |
|---|---|
| `main.c` | Screen, buttons, start and exit |
| `report.c` | Reports and deep probe |
| `net.c` | Speed-test responder |
