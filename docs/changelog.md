# Changelog

## 2027-01-01

- **ips_patch**: the channel file for HOS 23.6.0 [works on a console](findings/console_tests.md).

## 2026-12-31

- **wpa3_ips**: WPA3 as [one IPS file](components/wpa3_ips.md) for HOS 20.3.0 and 23.6.0, without loader or `subsdk0`. Passes the
  emulator tests on both. Not run on a console yet.
- **Driver**: also recognises a WPA3 network when Horizon asks to [join without a scan](findings/wpa3_port.md). Applies to the loader
  build too, from the next one on. Not run on a console yet.
- Correction: Nintendo's `wlan` can't host with WPA3 in 23.6.0 either. See [the port](findings/wpa3_port.md).
- [WPA3 on HOS 23.6.0 and as an IPS file](findings/wpa3_port.md): both look possible. All hooks found, nothing built.
- **ips_patch** also makes a file for HOS 23.6.0, with the channels only. Not run on a console yet.
- [`wlan` of HOS 23.6.0](findings/wlan_23.6.0.md) compared with 20.3.0: the chip firmware is identical, and an OLED gets 80 MHz
  without a patch.
- **ips_patch**: the 80 MHz fix and channels 149-165 as [one IPS file](components/ips_patch.md), without `subsdk0`. Not run on a
  console yet.

## 2026-12-27

- **Found the second half of slow WPA3**: Nintendo's firmware leaves out the step that encrypts the console's own answers,
  although [the chip's ROM has it](findings/speed.md#slow-on-wpa3). The chip code now puts it back. **probe 0.9.1** counts these
  frames. Not run on a console yet.
- The ROM reader works on a console: the whole ROM, read twice with the same result.
- **probe 0.9.0** and a separate [ROM reader build](components/probe.md#chip-rom-copy) copy the Wi-Fi chip's ROM for study on one's
  own PC. The diagnostic build also records what the router's requests to start and stop packing say. Not run on a console yet.
- **Fix for slow WPA3**: the chip code [decrypts the router's encrypted management messages](components/wpa3_chip.md#protected-management-frames)
  instead of letting the firmware drop them. **probe 0.8.1** shows how many. On a console it decrypts all of them, but
  [WPA3 is still slow](findings/speed.md): the console's own answers are the next suspect.
- **Found why WPA3 is slow**: the firmware [drops the router's encrypted requests](findings/speed.md) to pack packets together.
- **probe 0.8.0** and the diagnostic build count the encrypted messages that the firmware drops on WPA3, the
  [likely cause](findings/speed.md) of its low speed. Not run on a console yet.
- [Guide for Horizon-OC](guides/horizon_oc_80mhz.md): how to use the 80 MHz fix on its own.
- **probe 0.7.0** and the diagnostic build show how many packets the chip packs into one transmission. **speedtest** runs 3
  rounds and reports the median. Not run on a console yet.
- **Found why an OLED is stuck at 20 MHz**: Nintendo's driver never reads the option that names the model. See
  [speed](findings/speed.md). `wlan_patch.py --80mhz` repairs it. On a console, WPA2 is about twice as fast: 204 Mbit/s
  down, 290 up. WPA3 is still slow.
- The chip confirms WPA3 and H2E on a console, see [console tests](findings/console_tests.md).
- **WPA3 with a phone hotspot works**, on channel 149 and with the newer H2E login. The first try was refused, see
  [console tests](findings/console_tests.md).
- **Channel 149 works on a real OLED**: a phone hotspot that was invisible before now connects. See
  [console tests](findings/console_tests.md).
- **WPA3 works on a real OLED**, as do the loader and WPA2 with it. See the [first console test](findings/console_tests.md).
- **WPA3 chip code**: first [WPA3-only build](components/wpa3_chip.md), based on Bruno St John's code. Not run on a console yet.
- **WPA3 emulator test**: the chip code [passes all 13 tests](components/wpa3_test.md) against a simulated router.
- **WPA3 driver module**: first version, with the [patch tool](../driver/README.md) for `wlan`. Passes its emulator tests,
  reviewed twice. Not run on a console yet.
- **Loader**: Atmosphere's loader with one addition, which [loads our `wlan` files on emuMMC only](../loader/README.md).
  Not run on a console yet.
- **channel_patch**: optional [channels 149-165](components/channel_patch.md) for `U1` consoles, off by default. Not run on a
  console yet.
- [WPA3 research](findings/wpa3.md): Horizon knows WPA3, but its driver never starts such a connection.
- [WPA3 and sleep](findings/wpa3_and_sleep.md): a WPA3-only build is about 13 KB and needs nothing removed.
- Found why a European OLED can't see channels 149-165: its code `U1` selects a Japanese profile. See
  [channels](findings/channels.md).
- **Diagnostic `wlan` build**: [reports the real width and link rates](../driver/README.md) to the probe. Not run on a console
  yet.
- **probe 0.5.0** and **speedtest**: show the real channel width, link rates and retries, if the diagnostic `wlan` build is
  installed. Not run on a console yet.
- **probe 0.6.0** and the diagnostic build: [ask the Wi-Fi chip whether the connection is WPA3](components/probe.md#wpa3-or-not).
  Not run on a console yet.
- [Speed](findings/speed.md): what could limit it, and how to tell.
- **Channel width**: the driver does ask for 80 MHz, and the country profile allows it. See [wlan](findings/wlan_module.md).
- Correction: Nintendo's supplicant has WPA3 settings text but no WPA3 code. See [WPA3 research](findings/wpa3.md).
- [Credits](credits.md) page, and the project is now licensed under GPL-2.0-only.
- **widthcheck**: first version. Listens on Linux for the Switch's real channel width.
- **probe 0.4.0**: reports the radio profile in use. An OLED uses 1/1/0, the 80 MHz profile.
- **probe 0.3.0**: copies the encrypted `wlan` and `nifm` modules to the SD card.
- First look [inside `wlan`](findings/wlan_module.md): an OLED-only 80 MHz branch, and a WPA3 path that is switched off.
- **probe 0.2.0**: each experimental `nifm` call gets its own session, so one refusal can't spoil the report. Reports the
  current channel and signal on 15.0.0+. Large network buffers now step down to a size Horizon accepts. Masks the router
  address in the connection status.
- **speedtest**: protocol 2. Compares two ways of receiving UDP and flags UDP results that can't be trusted.
- First [measurements](findings/measurements.md) from an OLED, on channel 100. Horizon already allows 100-140, and most likely links at 20 MHz.

## 2026-12-26

- **probe 0.1.0**: first version. System and link report, network scan, speed-test responder, optional deep probe.
- **speedtest**: first version, protocol 1.
- **clm_dump**: firmware channel table decoder.
- Documentation split into one page per part.
