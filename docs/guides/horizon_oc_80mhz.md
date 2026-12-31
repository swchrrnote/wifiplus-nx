# 80 MHz Wi-Fi on the Switch OLED, as an optional patch for Horizon-OC

On HOS 20.3.0, a Switch OLED only uses 20 MHz channels on 5 GHz, although Nintendo's driver is meant to use 80 MHz.
Swapping two registers in one instruction of `wlan` fixes it. This page is only about that fix.

Labels used below: **Console** = seen on a real Switch. **Emulator** = Nintendo's own `wlan` code run on a PC.
**Source** = read in the binary or in source code. **Untested** = not tried.

## Three ways to ship it

| | (a) IPS file in `exefs_patches` | (b) Patch in the Horizon-OC loader | (c) Separate system module, patching at runtime |
|---|---|---|---|
| Change to Horizon-OC | None | Loader, config table, config tools | New module |
| Extra boot time | Not measured. No extra process | Not measured. No extra process | Not measured. One more module to start and to search memory |
| After a system update | Silently not applied if `wlan` changed | Applied only if the code still matches | Depends on how it searches |
| Which boot | Any Atmosphere boot, emuMMC and sysMMC | Any boot that uses `hoc.kip` | Any boot that starts the module |
| State | Bytes checked on a PC, untested on a console | Example code, never run | Not examined, not recommended |

**Suggested order:** start with (a). It needs no change in Horizon-OC and can be an optional download. Add (b) if you want
a config switch and a signature search that may survive system updates.

About (c): `wlan` starts early and builds its options in the function at `0xef620`, called from `0xe1d28` on the way to
opening a mode. A runtime patch must land before that. We have not examined whether a module can do this reliably.

(a) and (b) happen while Atmosphere's loader, or yours, loads `wlan`. Yours still applies IPS files
(`LocateAndApplyIpsPatchesToModule`), so (a) works with `hoc.kip` too. (Source, untested)

## The bug

`wlan` (title `0100000000000016`) contains `wpa_supplicant` and starts it with six options. The sixth is
`-pprod_model=aula` on an OLED. The fifth is `-K` with the debug setting `force_record_wpa_key`, and otherwise an empty
text. The option parser stops at the first item that does not start with `-`, so it never reads the model. The driver then
limits 5 GHz to 20 MHz (`bw_cap` 1 instead of 7). (Source and emulator. `bw_cap` 1 was also read on a console)

The fix puts the model before the empty text.

## The patch

HOS 20.3.0, `wlan` module ID `f5c497999bf5524e86c76576a890a3066cc79e6f`.

| Text offset | Original | New |
|---|---|---|
| `0xef7a4` | `E9 23 02 A9` (`stp x9, x8, [sp, #0x20]`) | `E8 27 02 A9` (`stp x8, x9, [sp, #0x20]`) |

The 4-byte instruction alone occurs 3 times in the module (`0xdcbf0`, `0xef7a4`, `0x11fae4`). This 16-byte signature occurs
exactly once, at `0xef798`. Patch its last 4 bytes. (Source)

```
C0 00 80 52   mov  w0, #6
5F 01 00 71   cmp  w10, #0
08 01 95 9A   csel x8, x8, x21, eq
E9 23 02 A9   stp  x9, x8, [sp, #0x20]
```

### What it changes

With only these bytes changed in the original module (Emulator):

- On an OLED, one request to the Wi-Fi chip differs: `bw_cap` for 5 GHz goes from 1 to 7 in station mode.
- Local play and the other modes send the same requests as before.
- With model `nx`, all modes send the same requests as before.

The instruction only makes `wlan` read the model name. Every model but the OLED passes `nx`, so the patch does nothing
there. Whether other models could use 80 MHz at all would need a different change (forcing `bw_cap`), and is unexamined.

## (a) IPS file

```
/atmosphere/exefs_patches/wlan_80mhz/F5C497999BF5524E86C76576A890A3066CC79E6F.ips
```

The whole file is 17 bytes:

```
50 41 54 43 48   "PATCH"
0E F8 A4         offset 0x0EF8A4
00 04            length 4
E8 27 02 A9      new bytes
45 4F 46         "EOF"
```

- The offset is `0xef8a4`, not `0xef7a4`: Atmosphere counts from the start of the NSO file, whose header is `0x100` bytes.
- The file name is the module ID in hex (trailing zeros of the 32-byte ID may be left out) plus lowercase `.ips`. The
  folder name under `exefs_patches` is free. (Source: `patcher_api.cpp`, Atmosphere 1.12.3)
- The loader does not compare the original bytes. Only the module ID protects against patching the wrong file.
- `exefs_patches` is not per emuMMC: the file also applies on CFW sysMMC.
- Checked: applying these bytes behind a `0x100` header changes only the intended instruction. **Untested on a console.**
- To remove it, delete the file and reboot.

## (b) Patch in the Horizon-OC loader

Written against commit `4504296`. The code below passed a compiler syntax and type check (devkitA64 GCC 16.1, Atmosphere
1.12.3 headers). It was **not built into a KIP and never run**.

New file `oc/wlan/wlan.hpp`:

```cpp
/* SPDX-License-Identifier: GPL-2.0-only */
#pragma once

#include "../oc_common.hpp"

namespace ams::ldr::hoc::wlan {

    void Patch(uintptr_t text, size_t text_size);

}
```

New file `oc/wlan/wlan.cpp`:

```cpp
/* SPDX-License-Identifier: GPL-2.0-only */
#include "wlan.hpp"

namespace ams::ldr::hoc::wlan {

    namespace {

        /* wlan 20.3.0, text+0xef798: mov w0, #6; cmp w10, #0; csel x8, x8, x21, eq; stp x9, x8, [sp, #0x20] */
        constexpr u32 Signature[] = { 0x528000C0, 0x7100015F, 0x9A950108, 0xA90223E9 };

        /* stp x8, x9, [sp, #0x20]: the model option goes before the empty one, so wpa_supplicant reads it. */
        constexpr u32 SwappedStore = 0xA90227E8;

    }

    void Patch(uintptr_t text, size_t text_size) {
        if (C.wlan80MhzEnable == 0) {
            return;
        }

        u32 *match = nullptr;
        size_t count = 0;
        for (uintptr_t ptr = text; ptr + sizeof(Signature) <= text + text_size; ptr += sizeof(u32)) {
            if (std::memcmp(reinterpret_cast<void *>(ptr), Signature, sizeof(Signature)) == 0) {
                match = reinterpret_cast<u32 *>(ptr);
                count++;
            }
        }

        /* Another system version, or already patched. wlan must still start, so never CRASH here. */
        if (count != 1) {
            LOGGING("wlan 80MHz: %zu matches, not patched", count);
            return;
        }

        PATCH_OFFSET(&match[3], SwappedStore);
        LOGGING("wlan 80MHz: patched");
    }

}
```

Changes in `ldr_process_creation.cpp`:

```cpp
#include "oc/wlan/wlan.hpp"

/* Next to g_is_pcv and g_is_ptm. */
bool g_is_wlan;

/* Where those two are set. */
g_is_wlan = meta->aci->program_id == ncm::SystemProgramId::Wlan;

/* After the ptm block: hashes are checked and IPS patches applied, permissions not yet set. */
if (g_is_wlan) {
    hoc::wlan::Patch(map_address + nso_header->text_dst_offset, nso_header->text_size);
}
```

Config, off by default. In `oc/customize.hpp`, take one word from `reserved` so the table keeps its size:

```cpp
    u32 pcvLogVerbosity;

    u32 wlan80MhzEnable;

    u32 reserved[56];
```

In `oc/customize.cpp`:

```cpp
.pcvLogVerbosity = 2,

/* wlan 80 MHz on OLED. 0: off (default), 1: on */
.wlan80MhzEnable = 0,
```

Your config tools need the new field as well: `hoc-clk` has its own copy of `CustomizeTable` in
`sysmodule/src/file/kip.hpp`, plus the value list in `common/include/hocclk/config.h`, the read and write code in
`kip.cpp`, and the menu. The layout does not move, so whether to raise `CUST_REV` is your choice.

If the IPS file from (a) is also installed, it is applied first, the search finds nothing and only logs that.

## Other system versions

The patch is for 20.3.0. [23.6.0 does not have the bug](../findings/wlan_23.6.0.md): an OLED gets 80 MHz there by itself.
Versions in between were not examined. To check one:

1. Unpack its `wlan` and search for the 16-byte signature. Register or code changes can break the match even if the bug is
   still there.
2. If there is exactly one match, check that the code around it still builds the supplicant's option list.
3. Patch, then check the width on a console (below). One match alone does not prove the patch is right.

The IPS file needs a new file for every new module ID.

## Checking it on a console

1. Use a router with 5 GHz set to allow 80 MHz. Compare without and with the patch, after a reboot each time.
2. Look up the Switch's link rate in the router's client list. 20 MHz can carry at most 173.3 Mbit/s here, so a higher rate
   means a wider channel. With the patch we saw 585-867 Mbit/s from the console.
3. Run a speed test against a wired PC on the local network. Use a large receive buffer: with 64 KiB, one download
   reached only about half the speed it had with 1 MiB.
4. Also try sleep and wake, flight mode on and off, and local play.

To read `bw_cap` and the width from the chip itself, our repository has a diagnostic build and a measuring app. That build
also contains our WPA3 changes and runs on emuMMC only.

## Results so far

One OLED, one router, HOS 20.3.0, Atmosphere 1.12.3, emuMMC, channel 100, PC on a cable, WPA2. The builds measured were
**our own build, which also contained WPA3 and channel changes**, not the fix alone and not (a) or (b). Mbit/s. (Console)

| Test | 20 MHz, one run | 80 MHz, one run | 80 MHz, later, median of 3 |
|---|---|---|---|
| Download, 1 connection, 64 KiB buffer | 80-84 | 108 | 121 |
| Download, 1 connection, 1 MiB buffer | 106-116 | 204 | 234 |
| Download, 4 connections | 101-117 | 176, with dropouts | 218 |
| Upload, 1 connection | 136-137 | 290 | 273 |
| Upload, 4 connections | 136 | 263 | 269 |
| Upload, UDP | 145-146 | 130 | 134 |

The chip reported 80 MHz and `bw_cap` 7 with the fix, and 20 MHz and `bw_cap` 1 without it.

## Risks and limits

- One console and one router. The fix by itself was tested in the emulator only.
- Local play is untested on a console. Long downloads, sleep and wake at 80 MHz, and long-term stability are untested.
- A download with 4 connections stalled for about a second in one run. The cause is unknown.
- A wider channel can do worse than a narrow one in crowded places. UDP upload was a little slower in our runs.
- A patched `wlan` is custom firmware. We limit our own loader to emuMMC. Yours is not limited that way and IPS files are
  not either, so whether to allow sysMMC is your decision and the user's.

## Open questions

- Does the IPS file apply to `wlan` at boot as expected, with Atmosphere's loader and with `hoc.kip`?
- Does local play still work on a console?
- From which version on is the bug gone? In 23.6.0 [it is](../findings/wlan_23.6.0.md), so the patch is not needed there.
- Do other routers and channels behave the same?
- Should this be in Horizon-OC itself, or stay a separate optional download?

## Credits and licence

The bug was found and the fix written by swchrrnote, in [wifiplus-nx](https://github.com/swchrrnote/wifiplus-nx). That
repository is GPL-2.0-only, and so is the example code here. Horizon-OC's loader is GPLv2, so the two fit together. Keep a
credit and a link when you use the code. The loader work builds on Atmosphere by SciresM and contributors.

Nintendo's files are not included and should not be shared, patched or not. The IPS file holds only the new instruction.
