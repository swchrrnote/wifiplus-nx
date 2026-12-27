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

**The console uses setting 1/1/0**, read with probe 0.4.0. So Horizon picks the profile that asks for 80 MHz. (High)

The request also looks well made: the driver takes the radio down first, and the reset routine is only seen running when a
session closes. (Medium)

**1/1/0 is a request, not a result.** It names the settings the driver sends. The chip and the router agree on the real width
later, and nothing in Horizon reports it.

Yet [our speed tests](measurements.md) look like 20 MHz.

| Suspect | Result |
|---|---|
| The driver doesn't ask for 80 MHz | Ruled out. The model name is set to `aula` for model 6 (`0xdf968`), passed on at start (`0xef71c`) and compared at `0x6b650`. The chip then gets `bw_cap` 7 (High) |
| The country profile forbids it | Ruled out. The firmware's own flag function (`0x1ad860`), run in an emulator, allows 40 and 80 MHz for `JP/1` and every other profile (High) |
| The join command asks for 20 MHz | Unlikely. It names a 20 MHz channel (`0x1000` in the channel value), but Bruno St John's published driver does the same with this firmware (Medium) |

What is left:

1. The chip still ends up at 20 MHz. The code that decides this is in the chip's ROM, which we don't have.
2. The link is wider, and something else limits speed to about 150 Mbit/s.

Only the running chip can tell these apart.

## Reading the real width

No service call found on 20.3.0 returns it:

- `SIGNAL_POLL` in the supplicant reports link speed and width, but `ExecWpaCommand` (`wlan:p` 18) only takes input and
  returns no reply.
- `wlan` 120 returns 0x2C bytes by design, but its data source is an empty stub in this build.
- `GetTxPower` (`wlan` 202) needs a test setting, so it returns `0x7fa6b`.

That leaves capturing the Wi-Fi traffic from another device, or a patched module. `wlan` 120 suits the second: its handler
at `0xe6e40` does nothing, so a patched module can answer there with values read from the chip.

## WPA3

- The connect function at `0x15550` has WPA3 settings: `key_mgmt SAE`, protected management frames required, and
  `sae_pwe 2`. But the `wpa_supplicant` in this build has no SAE code to use them. (High)
- It is used for security mode 9. The check at `0xe2f24` refuses that mode with error `0x1906b` unless a flag at `+0x1d4`
  is set. The only write found sets it to 0. (Medium: an indirect write could have been missed)
- The connect command accepts a **passphrase** of 8-63 characters, or a 64-digit key, and gives it to the supplicant. `nifm`
  sends the passphrase unchanged. (High)

**Turning the flag on is not enough.** The driver silently drops an SAE request. See [wpa3](wpa3.md) for the full path.

## Next

- Read the real width and link rate from the chip through a patched `wlan` 120.
