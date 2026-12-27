# Channels and power

**In short:** the firmware supports channels 36-140, and an EU OLED on HOS 20.3.0 [already allows 1-13, 36-64
and 100-140](measurements.md). Channels 149-165 are missing because of its country profile, not the chip.

## Profiles in the firmware

Decoded with [clm_dump](../components/clm_dump.md). The format is reverse-engineered; the 7.5 dBm entries match the
OLED's declared power, which supports the decoding.

| Profile | 5 GHz channels | Power limit | Note |
|---|---|---|---|
| `E0/0` | 36-140 | 15 dBm | European range, but too much power for an OLED |
| `XT/1` to `XT/3` | 36-64 | 7.5 dBm | Not what the tested OLED uses: it was on channel 100 |
| `JP/1` | 36-140 | 7.5 dBm | European range at OLED power, but a Japanese profile |
| `US/1` | 36-116, 132-140, 149-165 | 7.5 dBm | Includes channels not declared for the EU |

## What Nintendo declares

The EU leaflet lists the OLED at 5180-5320 and 5500-5700 MHz (channels 36-64 and 100-140), with 15 dBm on 2.4 GHz and
7.5 dBm on 5 GHz. (High)

**Rule for this project:** never use `E0/0` without a proven 7.5 dBm cap.

## "Channel 46"

Not a channel of its own. Most likely the centre of a 40 MHz pair, 44+48. (Medium)

## Country code `U1`

The tested OLED is a European console with factory country code `U1`. The driver has a table (`wlan` offset `0x137e30`) that
turns this into a chip profile. The firmware's own code then picks the entry. We ran that code in an emulator. (High)

| Factory code | Sent to the chip | Profile | 5 GHz channels |
|---|---|---|---|
| `U0` | `XT`, revision 963 | `XT/1` | 36-64 |
| `U1` | `JP`, revision 928 | `JP/1` | 36-140 |
| `U2` | `US`, revision 836 | `US/1` | 36-116, 132-140, 149-165 |
| `U4` | `CN`, revision 953 | `CN/1` | 36-64, 149-165 |

All four allow at most 7.5 dBm on 5 GHz.

## Channels 149-165

Some phones host 5 GHz hotspots on channel 149. A `U1` console can't see them.

- Extending `JP/1` takes 9 changed bytes in the firmware's table. In the emulator, the list becomes 36-64, 100-140 and
  149-165, all still limited to 7.5 dBm at every width. (High)
- We found nothing in `nifm` or `wlan` that hides channels above 140. (Medium)
- Using the `US` profile instead would lose 120-128.
- **Not declared:** Nintendo's EU leaflet for the OLED doesn't cover these channels, so this can only be an option that is off
  by default.
- **Local play:** the console must not host there. The driver uses the channel that Horizon asks for, so the option also
  blocks hosting on these channels.
- Built as an option of the patch tool, see [channels 149-165](../components/channel_patch.md). It
  [works on an OLED](console_tests.md).

## Radar channels

In the EU, 52-64 and 100-140 are shared with radar. The console must only listen there until it hears a router, must
follow the router when it moves, and must never host local play there.

## Open questions

- What is the real transmit power? The profile only sets the limit.
- What does `wlan_regulatory_domain_by_user` (21.0.0+, default `Default`) accept?
