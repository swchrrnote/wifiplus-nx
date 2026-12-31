# WPA3 on other system versions, and as an IPS file

**In short:** a port to HOS 23.6.0 looks straightforward, and WPA3 fits into an IPS file without `subsdk0`. Both come from
reading the code. Nothing is built.

## HOS 23.6.0

Functions of 20.3.0 and 23.6.0 were matched by their instructions, strings and callers.

- **Chip:** the [chip firmware is identical](wlan_23.6.0.md), so our chip code works unchanged. (High)
- **Structures:** every offset in `driver/wlan.h` that WPA3 uses is the same in the matched functions. (High)
- **Hooks:** all 13 places were found. (High)

| Hook | 20.3.0 | 23.6.0 |
|---|---|---|
| `hook_parse_rsn` | `0x2a68c`, `0x2a768`, `0x3e7a8`, `0x34cb0` | `0x30b20`, `0x30be8`, `0x414e8`, `0x37c50` |
| `hook_receive_eapol` | `0x22eb0` | `0x299c0` |
| `hook_scan_copy` | `0x17af0` | `0x1630c` |
| `hook_associate` | `0x6299c`, `0x629bc` | `0x60e18`, `0x60e3c` |
| `hook_before_join` | `0x665ac` | `0x64b28` |
| `hook_chip_event` | `0x62d80` | `0x612d0` |
| `hook_wake_on_wlan` | `0xe4620` | `0xdfba4` |
| `hook_set_mode` | `0x62dec` | `0x6133c` |
| `hook_firmware_loaded` | `0x1000c4` | `0xfea94` |

Still open: 23.6.0 can also host with WPA3 settings, which 20.3.0 can't. The hooks must leave that alone. The driver tests use
addresses of 20.3.0 throughout and need the same mapping.

## IPS only

An IPS file can change `main` but not add a module. Our driver has to fit into space that `main` does not use:

| Part | Size | Place in 20.3.0 | Place in 23.6.0 |
|---|---|---|---|
| Driver code | 3,756 | `0x5ac00`, 6,048 bytes | `0x59140`, 6,080 bytes |
| Chip code and constants | 15,069 | Unwind tables, `0x1445b0`, 142,748 bytes | `0x145550`, 137,788 bytes |
| Variables | 96 | After the zeroed data, `0x52e3c0`, 3,136 bytes | `0x5309c0`, 1,600 bytes |

- **Code:** the function there answers the supplicant's text command `BSS`, a detailed network listing. Its only caller is the
  command dispatcher. `wlan` contains no text that starts such a command. (Medium-High: one path takes commands from a queue, and
  its senders were not all traced.) To be safe, that call would be changed to answer "failed".
- **Unwind tables:** they serve C++ exceptions and stack traces. No function of `wlan` has a handler or cleanup entry. (High)
  Stack traces in crash reports of `wlan` could be wrong.
- The file would be about 19 KB and contain only our code, including the parts by Bruno (GPL-2.0-only, so with its source).
- **A half-installed state is not possible**, unlike with a patched `main` and a separate `subsdk0`.
- It would also apply to sysMMC when that is started with Atmosphere. Our [loader](emummc_loading.md) does not have this
  problem, so it stays the choice for emuMMC only. The IPS file needs no loader, so it would work next to Horizon-OC's.

## Several versions

One IPS file per version of `wlan`, named after its module ID. Atmosphere picks the right one, so one download can hold all of
them. For each version:

1. Unpack its `wlan` from one's own console and compare the chip firmware. If that differs, the chip hooks must be found again too.
2. Find the hooks and functions, and check the structure offsets.
3. Run the emulator tests against it.

20.3.0 and 23.6.0 have the same chip firmware, so the versions in between most likely have it too. (Medium, not checked) A
version that nobody has checked must be refused, not guessed.

## Order

First show on a console that WPA3 is fast on 20.3.0. Then make addresses and offsets a table per version, then the IPS file for
20.3.0, where it can be compared with the tested build, then 23.6.0.
