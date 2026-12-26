# How Horizon talks to Wi-Fi

| Module | Program ID | Role |
|---|---|---|
| `wlan` | `0100000000000016` | Nintendo's Wi-Fi driver |
| `nifm` | `010000000000000F` | Network manager: profiles, scanning, connecting |

Apps use `nifm`, which uses `wlan`.

## Services

| Service | Versions | Used by the probe |
|---|---|---|
| `nifm:s` | All | Main report |
| `wlan:inf` | Up to 14.1.2 | Signal strength |
| `wlan` | 15.0.0+ | Deep probe |
| `wlan:p` | 15.0.0+ | Deep probe, firmware version |
| `wlan:nd` | 15.0.0+ | Not used |

Names and command numbers come from Switchbrew. Most reply formats are undocumented.

## Commands of interest

| Command | Why |
|---|---|
| `nifm` 38, `GetAllowedChannels` | The channel list Horizon really uses |
| `nifm` 36, `GetCurrentAccessPoint` | Details of the current router |
| `wlan` 94, `GetAllowedChannels` | The same list from the driver |
| `wlan` 105, `GetConnectionStatus` | Current channel |
| `wlan` 202, `GetTxPower` (17.0.0+) | Could help prove a power cap |

## Settings (`wlan_config`)

| Setting | Versions | Default |
|---|---|---|
| `force_enable_80mhz_support` | 21.0.0+ | false |
| `wlan_regulatory_domain_by_user` | 21.0.0+ | `Default` |
| `support_wake_on_wlan` | 19.0.0+ | true |

Their effects are undocumented. The probe reads them and never sets them. `system_settings.ini` overrides are shared
with CFW sysMMC.
