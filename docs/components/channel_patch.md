# Channels 149-165

An optional part of the [patch tool](../../driver/README.md#patch): a console with factory country code `U1` can see and
join 5 GHz channels 149-165. Some phones host hotspots there, and the console can't see those.

- **Off by default.** Without `--channels-149`, nothing about channels changes in `wlan`.
- **Not declared:** Nintendo's EU leaflet for the OLED lists 5180-5320 and 5500-5700 MHz, not these channels. Using them
  is your own responsibility, and local rules apply.
- **[Works on an OLED](../findings/console_tests.md)** with a phone hotspot on channel 149. The rest below comes from an emulator
  and from reading the code.

## How to use

```sh
py -3 tools/wlan_patch.py --channels-149 main driver/build/subsdk0.elf ../wlan_output
```

The tool lists every change and says that the option is on. To turn it off again, patch without the option and copy
both `main` and `subsdk0`.

## What changes

The Wi-Fi chip's firmware has a table that says which channels each country profile allows. `U1` uses profile `JP/1`:
36-64 and 100-140. Nine bytes of the copy inside `wlan` extend it to 149-165. Why this profile, and how the table was
decoded, is in [channels and power](../findings/channels.md).

| Firmware address | `wlan` offset | Old > new | Meaning |
|---|---|---|---|
| `0x1dad7d`-`7f` | `0x1d177d`-`7f` | `09 11 1a` > `0c 19 19` | Channel set 2: 36-140 and 149-165 |
| `0x1dbafe` | `0x1d24fe` | `06` > `02` | 5 GHz locale 18 uses set 2 instead of set 6 |
| `0x1dbb03` | `0x1d2503` | `0c` > `0d` | 7.5 dBm regulatory limit on 36-177 |
| `0x1dbb07` | `0x1d2507` | `0c` > `0d` | 20 MHz rule on 36-177 |
| `0x1db1ec` | `0x1d1bec` | `0c` > `0d` | HT 20 MHz rule on 36-177 |
| `0x1db1f1` | `0x1d1bf1` | `0c` > `0d` | HT 40 MHz rule on 38-175 |
| `0x1db1f6` | `0x1d1bf6` | `03` > `04` | HT 80 MHz rule on 42-171 |

The limit ranges also name 144 and 169-177. These are not in the list of valid channels, so they stay unusable.
`US/0` shares channel set 2 and loses four channels. No `U0`, `U1`, `U2` or `U4` console selects it.

## No local play hosting there

| Address in `wlan` | Original | Leads to |
|---|---|---|
| `0xefe50` | `bl 0xb1130` | `hook_host_frequency` |

The function at `0xefd10` starts hosting. It turns the requested band and channel into a frequency at this place. The
hook does the same, and from 5745 MHz on leaves through the function's own exit for "not started" (`0xefe68`).
Nothing has been set up at that point.

`wlan` then answers the request as for any hosting that fails to start (result `0xe46b`): it closes the mode and enters
its failed state, which the request that closes `wlan` resets (Medium). What Horizon shows then is unknown.

Other routes, from reading the code:

- `0xefd10` has one caller (the request that creates a network), and only it calls the function that sets up the access
  point (`0x167c0`). Joining sets `wpa_supplicant` to station mode. No other place that selects access point mode was
  found. (Medium-High)
- Without a channel, `wpa_supplicant` uses 2462 MHz (`0x9b72c`), and its automatic selection then stays on 2.4 GHz.
  (Medium)

## Limits

- **Not a block on all sending.** `wlan` can send single local play frames (`0xd468c`). The original code already
  accepts channels 149-165 for them, and with this option the chip can send there. They go out only in modes that
  local play opens, not by hosting as described above. They are not blocked.
- If the chip's firmware moved a hosted network by itself, for example away from a radar channel, the hook would not see
  it. Whether it does is unknown.
- **Other factory codes:** the channel lists of `U0`, `U2` and `U4` do not change. The hosting hook does not look at the
  code, so a `U2` or `U4` console patched with the option could no longer host on 149-165. There is no reason to use the
  option on them.
- Only the channel table limits the transmit power here. What the radio really sends on these channels is unknown,
  including whether it was ever calibrated for them on EU consoles.

## Tested

In the [driver tests](../../driver/README.md#tested), with `main` patched both ways:

- Without the option: no channel change in `main`, and hosting goes where the original takes it.
- With it: exactly the nine bytes and the one hook differ, both are listed, unexpected original bytes are refused, and
  the chip's memory after loading is byte for byte as expected.
- Hosting: refused from 5745 MHz, otherwise the same settings and result as the original, also through the handler of
  the request. A removed hook is noticed.
- Joining and scanning on 149-165 hand on the same values as the original.
- The firmware's own regulatory code, unchanged, in an emulator: `U1` gets 36-64, 100-140 and 149-165, no limit above
  7.5 dBm at 20, 40 or 80 MHz, and the other codes are as before.

## Not tested

- Channels 153-165, WPA3 and sleep on these channels, and speed.
- What the chip's ROM does with these channels (country rules, radar and passive flags).
- Real transmit power.
- Local play after a refused start.
