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
| `nifm` 38, `GetAllowedChannels` | The channel list Horizon really uses. On 20.3.0: type-0x6 output buffer of u16, returns the count |
| `nifm` 36, `GetCurrentAccessPoint` | Details of the current router. On 20.3.0: type-0x1A buffer, 0x34 bytes |
| `nifm` 35, `GetScanData` | Scan results: the same 0x34-byte entries, returns the count |
| `wlan` 94, `GetAllowedChannels` | The same list from the driver |
| `wlan` 31, `GetCommunicationSetting` | The radio profile in use, three bytes |
| `wlan` 105, `GetConnectionStatus` | Current channel, at offset 6 of a 0x34-byte reply on 20.3.0 |
| `wlan` 106, `GetRssiAndSignalLevel` | Signal in dBm, then bars |
| `wlan` 202, `GetTxPower` (17.0.0+) | Could help prove a power cap |

### Access point entry (20.3.0)

Worked out from the probe's data.

| Offset | Size | Field |
|---|---|---|
| 0x0 | 0x21 | Network name: length, then 32 bytes |
| 0x21 | 6 | Router address |
| 0x28 | 4 | Signal in dBm |
| 0x2C | 1 | Bars |
| 0x2E | 2 | Channel |
| 0x30 | 1 | Authentication (6 = WPA2-PSK) |
| 0x31 | 1 | Encryption (4 = AES) |
| 0x32 | 2 | Unknown |

## Settings (`wlan_config`)

| Setting | Versions | Default |
|---|---|---|
| `force_enable_80mhz_support` | 21.0.0+ | false |
| `wlan_regulatory_domain_by_user` | 21.0.0+ | `Default` |
| `support_wake_on_wlan` | 19.0.0+ | true |

Their effects are undocumented. The probe reads them and never sets them. `system_settings.ini` overrides are shared
with CFW sysMMC.
