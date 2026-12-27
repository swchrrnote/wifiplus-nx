# nx-wlan loader

**State:** builds, and its decisions and cleanup pass about 80 cases in an emulator. It [works on an OLED](../docs/findings/console_tests.md): our files load on emuMMC.
The fallbacks have only run in the emulator.

## What it does

This is Atmosphere's `loader` system module with one addition. When `wlan` (`0100000000000016`) starts, it can load
`main` and `subsdk0` from a private SD card folder instead of the console's own `main`. Every other program loads
exactly as before.

`main.npdm` is not replaced.

## Conditions

Our files are used only if all of these hold:

1. The system is running on emuMMC. The loader asks Atmosphere's secure monitor.
2. `/atmosphere/nx-wlan/disable` does not exist.
3. The console's own `wlan` is the one from system version 20.3.0
   (module id `f5c497999bf5524e86c76576a890a3066cc79e6f`).
4. `/atmosphere/nx-wlan/exefs/` contains `main` and `subsdk0`, and that `main` has the same module id.
5. Both files come from the same run of the patch tool. It writes the same 16-byte pair id to bytes `0x6c` to `0x7b`
   of both NSO headers. The ids must be equal and not all zero.

If one fails, or if anything goes wrong while loading our files, `wlan` is loaded the normal way. The two are never
mixed: our files are used together or not at all.

The decision is made once, each time `wlan` starts.

## Status file

On emuMMC the loader writes `/atmosphere/nx-wlan/status.txt` with one line: `active` or `stock: <reason>`.

- If the SD card can't be opened or written, the old text can remain.
- It is written only when the text changes, and only if the `nx-wlan` folder exists.
- It keeps its text from the last boot that used this loader. sysMMC and other entries don't change it. Delete it before a
  test.
- `active` means our files were loaded. It does not mean Wi-Fi works.

## Build

Needs a devkitPro shell with devkitA64 and libnx, and a clean Atmosphere checkout at commit `5a18bc2` (1.12.3) with LF
line endings. Use a copy, the script changes it.

```sh
./build.sh /path/to/Atmosphere loader.kip            # with the patch
./build.sh --stock /path/to/Atmosphere stock.kip     # unmodified, for comparison
```

| File | Purpose |
|---|---|
| `nx-wlan-loader.patch` | the change to Atmosphere |
| `build.sh` | applies the patch and builds only `loader.kip` |
| `libnx_compat.h` | declares names missing from libnx 4.12.0. The loader does not use them |

## Install

1. Copy `loader.kip` to `/atmosphere/kips_emummc/loader.kip`.
2. Copy `main` and `subsdk0` to `/atmosphere/nx-wlan/exefs/`.
3. Add this entry to `/bootloader/hekate_ipl.ini`:

```ini
[CFW emuMMC + Wi-Fi mod]
pkg3=atmosphere/package3
kip1=atmosphere/kips_emummc/loader.kip
emummcforce=1
```

- `kip1` must come **after** `pkg3`. The last one wins, so the other order silently boots the stock loader.
- If your usual entry has other `kip1` lines, keep them and put ours last.
- Check the size or SHA-256 of `loader.kip` after copying. hekate doesn't notice a damaged file, and that entry would
  probably not boot.
- **Never put it in `/atmosphere/kips/`.** fusee loads everything there, also for sysMMC.
- Keep a second emuMMC entry without the `kip1` line.

## Switch off

Any one of these is enough:

- Boot the entry without the `kip1` line.
- Create a file or folder named `/atmosphere/nx-wlan/disable`. The name has no extension: Windows may hide an added
  `.txt`, and `disable.txt` does nothing.
- Delete `/atmosphere/nx-wlan/exefs/`.

If the console does not boot, use the entry without the `kip1` line.

## Limits

- Only for Atmosphere 1.12.3. The loader does not check this. With another version the console may not boot, so remove
  the `kip1` line before updating Atmosphere and rebuild.
- Only for `wlan` from system version 20.3.0. Other versions use the console's own files.
- Only one loader can run. Horizon-OC's `hoc.kip` is also a loader, so the two can't be used in the same entry.
- If our `wlan` loads but then crashes, the loader can't fall back. Use one of the ways above to switch it off.
- `/atmosphere/exefs_patches/` still applies to our files. A patch for the stock `main` would also match ours.
- Our files take priority over `/atmosphere/contents/0100000000000016/`, but a `main.npdm` there would still be used.

## Credits

- [Atmosphere](https://github.com/Atmosphere-NX/Atmosphere) by SciresM and contributors, GPL-2.0-only. This is a
  modified version of its loader, under the same license.
- [Horizon-OC](https://github.com/Horizon-OC/Horizon-OC) for the idea of a custom loader, and
  [emummc-overclocking](https://github.com/dominatorul/emummc-overclocking) for the idea of a file used only by the
  emuMMC entry. No code was taken from them.
