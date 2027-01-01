# IPS file: 80 MHz and channels 149-165

`tools/ips_patch.py` makes one small IPS file, for use without our loader and without `subsdk0`:

| HOS | Contents | Size |
|---|---|---|
| 20.3.0 | [80 MHz fix](../findings/speed.md) and [channels 149-165](channel_patch.md) | 107 bytes |
| 23.6.0 | Channels 149-165. An OLED [has 80 MHz already](../findings/wlan_23.6.0.md) | 98 bytes |

It does not contain WPA3, which is [a file of its own](wpa3_ips.md). Both can be installed at once.

**State:** passes the emulator tests. The 23.6.0 file [works on a console](../findings/console_tests.md), reported without details.
The 20.3.0 file has not run on one. The same changes to 80 MHz and to the
channel table have on 20.3.0, as part of our own builds.

## Read first

- **Not limited to emuMMC.** Atmosphere applies `exefs_patches` to sysMMC too when that is started with Atmosphere.
- **Only for `wlan` of HOS 20.3.0 and 23.6.0**, one file each. The file name is the module ID, so Atmosphere skips the file
  with another version, and both can be installed.
- **80 MHz** only does something on an OLED. **Channels 149-165** are only added for factory code `U1`.
- Nintendo does not declare channels 149-165 for the EU OLED. Using them is your own responsibility, and local rules apply.
- Not needed together with our own `main` and `subsdk0`, which can contain both.

## How to use

```sh
py -3 tools/ips_patch.py main output_folder
```

`main` is only read, to check the bytes to be replaced. Atmosphere does not check them. Copy the resulting `atmosphere`
folder to the SD card and reboot. To remove the patch, delete
`/atmosphere/exefs_patches/wlan_80mhz_channels149` (20.3.0) or `wlan_channels149` (23.6.0) and reboot.

The IPS file contains only our changes, nothing of Nintendo's.

## What changes

Addresses are those in the module. In the IPS file they are `0x100` higher, because Atmosphere counts from the start of the
file.

| 20.3.0 | 23.6.0 | Change |
|---|---|---|
| `0xef7a4` | - | 80 MHz: one instruction, so that `wlan` reads that this is an OLED |
| `0xefe50` | `0xe5dd0` | The call that turns band and channel into a frequency goes to the guard |
| `0x120cb0` | `0x122690` | 32 bytes of new code: the guard below |
| `0x1d177d` to `0x1d2507` | `0x1d08fd` to `0x1d1687` | The [nine bytes of the channel table](channel_patch.md#what-changes) |

**The guard** does the same as `hook_host_frequency` in our `subsdk0`: hosting local play from 5745 MHz on is refused through
`wlan`'s own exit. It is in the unused rest of the last page of code. Atmosphere 1.12.3 fills that with zeroes, checks the
hashes, applies the IPS files and then makes whole pages executable, in this order (`ldr_process_creation.cpp`). (High)

## Tested

`driver/test/ips.py` applies the file as Atmosphere does and runs `wlan`'s own code:

- Only the intended bytes differ, and the tool refuses a `main` with other bytes.
- 20.3.0: 80 MHz, the channel table and hosting pass the same checks as the options of the [patch tool](../../driver/README.md#patch).
- 23.6.0: the channel table and the function that starts hosting. Joining and scanning are not touched and not covered by these tests.
- Three deliberate faults in the guard are noticed.

Not tested: a console, and other custom loaders.
