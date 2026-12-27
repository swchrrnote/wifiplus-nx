# Channels and power

**In short:** the firmware supports channels 36-140, and an EU OLED on HOS 20.3.0 [already allows 1-13, 36-64
and 100-140](measurements.md). No channel patch is needed on this console.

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

The tested OLED is a European console, yet its factory country code is `U1`. The firmware's table has no `U1` entry, so it
is unclear which profile is used.

The allowed list matches the range of `E0/0` and the `JP` profiles (36-140), not the `US` ones. (High for the list, Low
for which profile is behind it) The transmit power in use is unknown.

## Radar channels

In the EU, 52-64 and 100-140 are shared with radar. The console must only listen there until it hears a router, must
follow the router when it moves, and must never host local play there.

## Open questions

- Which profile does the console use, and at what power? Needs Phase 2.
- Do consoles with other country codes get a shorter list?
- What does `wlan_regulatory_domain_by_user` (21.0.0+, default `Default`) accept?
