# IPS file: 80 MHz and channels 149-165

`tools/ips_patch.py` makes one 107-byte IPS file with the [80 MHz fix](../findings/speed.md) and
[channels 149-165](channel_patch.md), for use without our loader and without `subsdk0`. WPA3 is not possible this way.

**State:** passes the emulator tests. The IPS file itself has not run on a console. The same changes to 80 MHz and to the
channel table have, as part of our own builds.

## Read first

- **Not limited to emuMMC.** Atmosphere applies `exefs_patches` to sysMMC too when that is started with Atmosphere.
- **Only for `wlan` of HOS 20.3.0** (module `F5C497999BF5524E86C76576A890A3066CC79E6F`). With another version Atmosphere
  skips the file.
- **80 MHz** only does something on an OLED. **Channels 149-165** are only added for factory code `U1`.
- Nintendo does not declare channels 149-165 for the EU OLED. Using them is your own responsibility, and local rules apply.
- Not needed together with our own `main` and `subsdk0`, which can contain both.

## How to use

```sh
py -3 tools/ips_patch.py main output_folder
```

`main` is only read, to check the bytes to be replaced. Atmosphere does not check them. Copy the resulting `atmosphere`
folder to the SD card and reboot. To remove the patch, delete
`/atmosphere/exefs_patches/wlan_80mhz_channels149` and reboot.

The IPS file contains only our changes, nothing of Nintendo's.

## What changes

Addresses are those in the module. In the IPS file they are `0x100` higher, because Atmosphere counts from the start of the
file.

| Address | Change |
|---|---|
| `0xef7a4` | 80 MHz: one instruction, so that `wlan` reads that this is an OLED |
| `0xefe50` | The call that turns band and channel into a frequency goes to `0x120cb0` |
| `0x120cb0` | 32 bytes of new code: the guard below |
| `0x1d177d` to `0x1d2507` | The [nine bytes of the channel table](channel_patch.md#what-changes) |

**The guard** does the same as `hook_host_frequency` in our `subsdk0`: hosting local play from 5745 MHz on is refused through
`wlan`'s own exit. It is in the unused rest of the last page of code. Atmosphere 1.12.3 fills that with zeroes, checks the
hashes, applies the IPS files and then makes whole pages executable, in this order (`ldr_process_creation.cpp`). (High)

## Tested

`driver/test/ips.py` applies the file as Atmosphere does and runs `wlan`'s own code:

- Only the intended bytes differ, and the tool refuses a `main` with other bytes.
- 80 MHz, the channel table and hosting pass the same checks as the options of the [patch tool](../../driver/README.md#patch).
- Three deliberate faults in the guard are noticed.

Not tested: a console, and other custom loaders.
