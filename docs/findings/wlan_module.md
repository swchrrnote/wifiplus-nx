# Inside Nintendo's `wlan` module

HOS 20.3.0, build ID `f5c497999bf5524e86c76576a890a3066cc79e6f`. Read with Ghidra from a module copied off our own
console. Addresses are offsets from the start of the module and apply to this build only.

## Embedded chip firmware

The image at `0x176a00` is **byte-identical** to the 7.35.252.108 file described in [firmware](firmware.md). (High)

## Channel width

Horizon opens the driver with a three-byte communication setting. The first two bytes, class and number, choose a table
of radio settings. The function at `0x6c030` sends them to the chip.

| Class/number | Used for | 5 GHz `bw_cap` | `vhtmode` |
|---|---|---|---|
| 1/1 | Station (`wlan0`) | **7 (80 MHz) on an OLED**, 1 (20 MHz) on other models | 1 |
| 1/2 to 1/4 | Other modes | 1 (20 MHz) | 0 |
| 2/0 to 2/4 | Other modes | 1 (20 MHz) | 0 |

- The OLED test is a model check: product model 6 is passed on as `prod_model=aula`, and `0x6b5b0` turns that into the
  80 MHz branch. (High)
- 2.4 GHz is always 20 MHz. (High)
- A separate reset routine at `0x6b900` sets both bands to 20 MHz and turns `vhtmode` off. (High)

**So the driver can already ask for 80 MHz on an OLED, yet [our speed tests](measurements.md) look like 20 MHz.** Possible
reasons, none confirmed:

1. Normal Wi-Fi uses a setting other than 1/1, so it never reaches the 80 MHz branch.
2. The reset routine runs afterwards.
3. The chip refuses, for example because of the country profile.
4. The link is 80 MHz, and something else limits speed to about 150 Mbit/s.

The active setting can be read with `wlan` command 31, which would test the first one.

## WPA3

- The module contains a full `wpa_supplicant` with SAE. The connect function at `0x15550` has a complete WPA3 path:
  `key_mgmt SAE`, protected management frames required, and `sae_pwe 2`. (High)
- It is used for security mode 9. The check at `0xe2f24` refuses that mode with error `0x1906b` unless a flag at `+0x1d4`
  is set. The only write found sets it to 0. (Medium: an indirect write could have been missed)
- The connect command accepts a **passphrase** of 8-63 characters, or a 64-digit key, and gives it to the supplicant. So
  the module has what WPA3 needs, provided `nifm` sends the passphrase. (High for the module, `nifm` unchecked)

**Turning the flag on is unlikely to be enough.** The chip firmware shows no sign of SAE support, and `nifm` may not
recognise WPA3 networks. Still, Bruno's on-chip code may not be the only route.

## Next

- Read the active setting on the console.
- Check how `nifm` classifies WPA3 networks and what it sends to `Connect`.
- Check whether the host SAE path can work with the stock firmware.
