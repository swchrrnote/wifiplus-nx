# nx-wlan

Better Wi-Fi for Horizon OS on the **Switch OLED**, on **emuMMC only**: WPA3, more 5 GHz channels and higher speed.

**State:** **WPA3 works on a real OLED**, including after sleep, and WPA2 still works as before
([first test](docs/findings/console_tests.md)). That is one console and one router so far, and local play is untested. A phone
hotspot on channel 149 works too. A
[fault in Nintendo's driver](docs/findings/speed.md) keeps an OLED at 20 MHz. With our fix, WPA2 is about twice as fast: 204
Mbit/s down and 290 up. WPA3 is still slow; the cause is found and a fix is being tested.

Only for system version 20.3.0 with Atmosphere 1.12.3.

## How it works

Nintendo's own Wi-Fi driver, `wlan`, stays in charge. We patch a copy of it and load a small module next to it.

```
 Games, settings screen
        |
      nifm              network manager, unchanged
        |
      wlan              Nintendo's driver, a few instructions changed   <-- loader/ picks this copy, on emuMMC only
        |  \
        |   subsdk0     our module                                      <-- driver/
        |
   Wi-Fi chip           Nintendo's firmware + WPA3 code                 <-- chip/
        |
      Router
```

1. **Start:** our version of Atmosphere's loader checks that emuMMC is running and that the files match. If anything is
   wrong, it loads Nintendo's `wlan` instead.
2. **Chip:** each time Wi-Fi starts, `wlan` copies its firmware into the chip. Our module adds the WPA3 code behind it.
   Nothing on the chip is permanent.
3. **Connecting with WPA3:** Horizon sees a WPA3-only network as WPA2. Our module gives the password to the chip, which does
   the WPA3 handshake and reports back.
4. **Everything else:** WPA2, mixed WPA2/WPA3 networks and local play use Nintendo's own code path.
5. **Sleep:** on WPA3, the console disconnects while asleep and connects again after waking up.

The patching happens on your PC, with files from your own console. This repository contains no Nintendo code.

## Folders

| Folder | Contents | More |
|---|---|---|
| `chip/` | WPA3 code that runs on the Wi-Fi chip, mostly by Bruno St John | [Page](docs/components/wpa3_chip.md) |
| `driver/` | Our module `subsdk0`, and its emulator tests | [Page](driver/README.md) |
| `loader/` | Our change to Atmosphere's loader | [Page](loader/README.md) |
| `probe/` | Measuring app for the console | [Page](docs/components/probe.md) |
| `tools/` | Python tools for the PC | [Patch tool](driver/README.md#patch), [channels](docs/components/channel_patch.md), [IPS file](docs/components/ips_patch.md), [speed test](docs/components/speedtest.md) |
| `docs/` | One page per part, and what we found out | [Overview](docs/main.md) |

`results/` is created by the first measurement. It is private: it may contain router addresses.

## Where to go next

- [Take measurements](docs/measuring.md)
- [Build it](docs/building.md)
- [How WPA3 fits into Horizon](docs/findings/wpa3.md)
- [Changelog](docs/changelog.md) and [plan](PLAN.md)

## Credits and license

The WPA3 chip code is by **Bruno St John**, and the loader is a modified version of **Atmosphere**'s. See
[credits](docs/credits.md) for everyone this builds on.

Copyright (C) 2026 swchrrnote. Licensed under GPL-2.0-only, see [LICENSE](LICENSE), except files that say otherwise:
`chip/a3/` and `chip/boot.S` are BSD-2-Clause-Patent, copyright Bruno St John. There is no warranty. Not affiliated with
Nintendo.
