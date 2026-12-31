# `wlan` in HOS 23.6.0

Compared with 20.3.0 by reading the code. Nothing here has run on a console.

| | 20.3.0 | 23.6.0 |
|---|---|---|
| Module ID | `f5c497999bf5524e86c76576a890a3066cc79e6f` | `bfb3ab87653eafc76098dce8e2004da7c752b285` |
| Chip firmware | 7.35.252.108 | **Byte for byte the same**, at `0x175b80` in the module |
| 80 MHz on an OLED | Lost through [a fault](speed.md) | **On by itself** |
| Factory code `U1` | `JP`, revision 928 | The same |

## 80 MHz

The model is no longer passed as an option (`prod_model` is gone). `0xb31d0` answers yes if the setting
`force_enable_80mhz_support` is on **or** the model is 6, the OLED. When station mode is opened, `0x6a514` asks it, and a yes
makes the 5 GHz `bw_cap` 7 (up to 80 MHz) at `0x6a680`. (High)

So our 80 MHz fix is not needed there, and the setting would only matter for other models. In which version this changed is
unknown: the setting appeared in 21.0.0.

## What a port needs

- **Chip code and channel table:** the same bytes at new places in the module.
- **Local play guard:** the channel is turned into a frequency at `0xe5dd0` (`bl 0xb3230`), and the exit for "not started" is
  `0xe5cbc`. There are 2,428 unused bytes after the code (`0x122684`). Done in the [IPS file](../components/ips_patch.md).
- **WPA3:** the driver's hooks have to be found again. Of 13 places, a simple comparison finds 6. The rest of the code was
  compiled differently.
- New: `wlan_regulatory_domain_by_user` can replace the factory code (`0xb2a60`). Not examined further.
