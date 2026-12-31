# WPA3 as an IPS file

`tools/wpa3_ips.py` puts [our WPA3 driver](../../driver/README.md) and the [chip code](wpa3_chip.md) into one IPS file of
18,996 bytes, for HOS 20.3.0 or 23.6.0. It needs no loader and no `subsdk0`, so it also works next to other custom loaders.

**State:** passes the emulator tests on both versions. The IPS files have not run on a console. On 20.3.0 the same driver code
[has](../findings/console_tests.md), loaded as `subsdk0`. On 23.6.0 none of this has ever run.

## Read first

- **Not limited to emuMMC.** Atmosphere applies `exefs_patches` to sysMMC too when that is started with Atmosphere. For emuMMC
  only, use [our loader](../../loader/README.md).
- **Never together with our loader build.** Remove `/atmosphere/nx-wlan` and its loader entry first. Its `main` has the same
  module ID, so the IPS file would be applied on top of it, and the Wi-Fi chip could then run mismatched code.
- **Only for `wlan` of 20.3.0 and 23.6.0**, one file each. With another version Atmosphere skips the file and Wi-Fi is stock.
- **Compare the SHA-256 after copying.** Atmosphere stops with an error if an IPS file is cut short.
- [80 MHz and channels 149-165](ips_patch.md) are a separate file. Both can be installed at once.

## Build and use

Build [chip/](wpa3_chip.md#building) and [driver/](../../driver/README.md#build), then:

```sh
py -3 tools/wpa3_ips.py main output_folder
```

`main` is only read. The tool refuses anything but the known original, because Atmosphere doesn't check. Copy the `atmosphere`
folder to the SD card and reboot. To remove it, delete `/atmosphere/exefs_patches/wlan_wpa3` and reboot.

## Sharing it

The file contains only our code and Bruno St John's, nothing of Nintendo's or Cypress's beyond addresses and changed
instructions. It is GPL-2.0-only: pass on [LICENSE](../../LICENSE), [chip/a3/LICENSE](../../chip/a3/LICENSE) and where to get
the source.

## Where the code goes

An IPS file can't add a module, so the code takes space in `main` that `wlan` does not use
([evidence](../findings/wpa3_port.md#unused-space)):

| Part | Size | 20.3.0 | 23.6.0 |
|---|---|---|---|
| Driver code | 3,740 of 6,048 bytes | `0x5ac00` | `0x59140` |
| Constants and chip code | 15,013 of 15,360 bytes | `0x163740` | `0x163380` |
| Variables, not in the file | 84 bytes | `0x52e3c0` | `0x5309c0` |

Another 13 instructions of `wlan` and 11 places in the chip firmware lead to it, as in the loader build. One more makes the
supplicant command `BSS`, whose code is replaced, answer "failed".

`driver/wlan-<version>.ld` holds all addresses of one version, and `driver/ips.ld` the layout. The tool works out from them what
each instruction must have been, so a wrong address stops it.

## Tested

`driver/test/ips_wpa3.py main` applies the file as Atmosphere does and runs `wlan`'s own code in an emulator. It repeats the
tests of the loader build on both versions: joining with the real chip code and a simulated router, WPA2 with the same requests
as the original, wrong passwords, every failure, sleep choice, mode changes and events. New ones:

- Only the listed bytes differ, and the variables start as zeroes.
- `BSS` fails, and other commands answer as before.
- Together with the channel IPS file, in any order.
- 18 deliberate faults are noticed on 23.6.0, and 19 on 20.3.0.

A separate review with its own tools found no defect in where the code goes and what refers to it.

Not tested: a console, local play, the time after a real sleep, and on 23.6.0 the rest of the system (`nifm`, settings).
