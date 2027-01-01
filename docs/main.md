# nx-wlan documentation

One page per part of the project. [PLAN.md](../PLAN.md) says what comes next; these pages describe what exists and what
is known.

## Components

| Page | What it is | State |
|---|---|---|
| [probe](components/probe.md) | Measuring app for the console | Works on an OLED (HOS 20.3.0) |
| [speedtest](components/speedtest.md) | PC speed tool and its protocol | Works with an OLED; UDP download not reliable |
| [widthcheck](components/widthcheck.md) | Linux script that shows the real channel width | Capture works; no clear answer yet |
| [wpa3_chip](components/wpa3_chip.md) | WPA3 code for the Wi-Fi chip, and the tool that adds it | [Works on an OLED](findings/console_tests.md) |
| [wpa3_test](components/wpa3_test.md) | Runs that code on the PC against a simulated router | All 13 tests pass |
| [WPA3 driver module](../driver/README.md) | Connects Horizon to the WPA3 chip code, and the tool that patches `wlan` | [Works on an OLED](findings/console_tests.md); local play untested |
| [Loader](../loader/README.md) | Loads our `wlan` files on emuMMC only | [Works on an OLED](findings/console_tests.md) |
| [channel_patch](components/channel_patch.md) | Optional: channels 149-165 on `U1` consoles, off by default | [Works on an OLED](findings/console_tests.md) |
| [ips_patch](components/ips_patch.md) | Channels 149-165 (and 80 MHz on 20.3.0) as one IPS file | 23.6.0 works on a console, 20.3.0 passes the emulator tests |
| [wpa3_ips](components/wpa3_ips.md) | WPA3 as one IPS file for 20.3.0 or 23.6.0, without a loader | Passes the emulator tests, not run on a console |
| [clm_dump](components/clm_dump.md) | Lists the channel profiles in the Wi-Fi firmware | Works on the known image |

## Findings

| Page | Question it answers |
|---|---|
| [channels](findings/channels.md) | Which channels can the hardware use, and at what power? |
| [measurements](findings/measurements.md) | What did real runs show? |
| [firmware](findings/firmware.md) | What runs on the Wi-Fi chip? |
| [console_tests](findings/console_tests.md) | What did our builds do on a real console? |
| [speed](findings/speed.md) | What keeps it near 150 Mbit/s? |
| [wlan_module](findings/wlan_module.md) | How does Nintendo's driver set width and security? |
| [wpa3](findings/wpa3.md) | What is missing for WPA3, and what is the route? |
| [wpa3_and_sleep](findings/wpa3_and_sleep.md) | How can WPA3 be added without breaking sleep? |
| [horizon_services](findings/horizon_services.md) | How does Horizon talk to Wi-Fi? |
| [wpa3_port](findings/wpa3_port.md) | Can WPA3 work on other versions, and as an IPS file? |
| [wlan_23.6.0](findings/wlan_23.6.0.md) | What changed in `wlan` of HOS 23.6.0? |
| [emummc_loading](findings/emummc_loading.md) | How can a change load on emuMMC only? |

## Guides

- [Taking measurements](measuring.md)
- [Building](building.md)
- [Changelog](changelog.md)
- [Credits](credits.md)
- [80 MHz fix as an optional patch for Horizon-OC](guides/horizon_oc_80mhz.md)

## Rules for these pages

- Every new block gets its own page, linked here, in the same change that adds it.
- Findings carry a confidence level. **High**: read in source, binary or an official document. **Medium**: strong
  inference. **Low**: user reports.
- "Tested" means on a real console. Anything else says what it was tested on.
- Credit the source of every outside finding, tool or piece of code, on the page and in [credits](credits.md).
- Never include passwords, keys, network names or Nintendo's files.
