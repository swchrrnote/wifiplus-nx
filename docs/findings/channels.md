# Channels and power

**In short:** the firmware already has a European profile with channels 36-140. The channel limit appears to come from
the profile Horizon selects, not from the hardware.

## Profiles in the firmware

Decoded with [clm_dump](../components/clm_dump.md). The format is reverse-engineered; the 7.5 dBm entries match the
OLED's declared power, which supports the decoding.

| Profile | 5 GHz channels | Power limit | Note |
|---|---|---|---|
| `E0/0` | 36-140 | 15 dBm | European range, but too much power for an OLED |
| `XT/1` to `XT/3` | 36-64 | 7.5 dBm | Probably used by an EU OLED today. Unproven |
| `JP/1` | 36-140 | 7.5 dBm | European range at OLED power, but a Japanese profile |
| `US/1` | 36-116, 132-140, 149-165 | 7.5 dBm | Includes channels not declared for the EU |

## What Nintendo declares

The EU leaflet lists the OLED at 5180-5320 and 5500-5700 MHz (channels 36-64 and 100-140), with 15 dBm on 2.4 GHz and
7.5 dBm on 5 GHz. (High)

**Rule for this project:** never use `E0/0` without a proven 7.5 dBm cap.

## "Channel 46"

Not a channel of its own. Most likely the centre of a 40 MHz pair, 44+48. (Medium)

## Radar channels

In the EU, 52-64 and 100-140 are shared with radar. The console must only listen there until it hears a router, must
follow the router when it moves, and must never host local play there.

## Open questions

- Which profile does the console use, and which channels does Horizon allow? The [probe](../components/probe.md) reports
  the allowed list; the profile needs Phase 2.
- What does `wlan_regulatory_domain_by_user` (21.0.0+, default `Default`) accept?
