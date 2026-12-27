# Taking measurements

Two parts: [`probe/nxwlan-probe.nro`](components/probe.md) runs on the Switch, [`tools/speedtest.py`](components/speedtest.md) runs on the PC.
The app changes no settings and writes only to `/switch/nxwlan-probe/` on the SD card.

Version 0.1.0 has run on an OLED. The app and PC tool must be from the same version.

## Set up once

1. Copy `probe/nxwlan-probe.nro` to `/switch/` on the SD card.
2. Boot **emuMMC**.
3. Open it with **full memory**: hold R while starting any game, then pick NX WLAN Probe.
   Opened from the Album instead, it may get smaller network buffers and lower speeds.
4. Connect the PC to the router **by cable**. If the PC is also on Wi-Fi, turn that off while testing.

If all Nintendo servers are blocked, Horizon's own connection test may fail and drop the network.

## Each run (about 3.5 minutes for 3 rounds)

1. Open the app and wait for "Ready for the PC speed test".
2. On the PC, from the `nx-wlan` folder:

   ```powershell
   py -3 tools/speedtest.py --label ch36-80mhz
   ```

   If it can't find the Switch, add the address shown on its screen:
   `py -3 tools/speedtest.py 192.168.1.50 --label ch36-80mhz`
3. While it runs, look the Switch up on the router's client page and note the **channel width** and **link rate**.
   Horizon does not report either one.

Close the app and open it again after changing the router's channel, so the report matches the run.

| Run | Label | Why |
|---|---|---|
| Router on channel 36, 80 MHz, Switch 2-3 m away | `ch36-80mhz` | The main result |
| Same, a second time | `ch36-80mhz-b` | Shows how much results vary |
| Docked, network cable in the dock | `lan` | Shows the limit without Wi-Fi |
| Router on channel 100, 80 MHz | `ch100` | Done; repeat to compare |
| Router on channel 120, if it offers it | `ch120` | Does it connect? |

After switching to channel 100 the router may stay silent for a minute or more while it checks for radar.

## Deep probe (optional, last)

Press **Y**, then **A**. It asks Nintendo's Wi-Fi module for its own channel list, status, power and firmware version.
It only reads, but nobody has documented these calls, so it could drop Wi-Fi or stop at an error screen. If it does, hold
POWER for 12 seconds and reboot. `deep-steps-*.txt` on the SD card then shows which call did it.

## What to send back

- The `results` folder on the PC. It already includes the main report for each run.
- After a deep probe, also the newest files in `/switch/nxwlan-probe/`.
- The width and link rate from the router.

Network names are masked and the Wi-Fi password is never written. Router hardware addresses (BSSIDs) of yours and nearby
networks may still appear in the raw data, so don't post these files publicly.

## Reading the numbers

- Above 173 Mbit/s over Wi-Fi: the link is wider than 20 MHz. Above 400: it is 80 MHz.
- UDP much faster than TCP: Horizon's network stack is the limit, not the radio.
- LAN about as slow as Wi-Fi: also points to the network stack.

