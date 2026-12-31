# WPA3 on other system versions, and as an IPS file

**In short:** WPA3 works in the emulator on HOS 20.3.0 and 23.6.0, as [one IPS file](../components/wpa3_ips.md) without
`subsdk0`. This page has the reasons why it is safe to place it there.

## HOS 23.6.0

Functions of 20.3.0 and 23.6.0 were matched by their instructions, strings and callers.

- **Chip:** the [chip firmware is identical](wlan_23.6.0.md), so our chip code works unchanged. (High)
- **Structures:** every offset in `driver/wlan.h` that WPA3 uses is the same in the matched functions. (High)
- **Joining without a scan:** `nifm` can ask for that (`force_skip_scan`), in both versions. `wlan` then passes the router's
  address from the saved network (`0x20fd8` and `0x27aa8`). Our hook compared where the address is stored, so it would have taken
  such a WPA3 network for WPA2 and the join would have failed. It now compares the address itself. (High)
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

**No WPA3 of its own.** `wlan` contains the settings text `key_mgmt SAE`, in 23.6.0 also for hosting. But the supplicant refuses
that setting: run in the emulator, its parser returns an error in both versions. Its check of clients refuses WPA3 too. So there
is nothing for our hooks to disturb. (High) An earlier version of this page said that 23.6.0 can host with WPA3. That was wrong.

One difference: when the chip firmware can't be loaded, 23.6.0 returns -79 instead of -1. Our hook uses that same exit.

## Unused space

- **Code:** the function there answers the supplicant's text command `BSS `, a detailed network listing. One call leads to it,
  from the command dispatcher. All commands are built inside `wlan`, directly or through a queue of 32 entries. All senders
  were traced in both versions, and each uses a fixed text such as `SET_NETWORK` or `BSS_FLUSH 0`, never `BSS `. (High) That call
  now answers "failed" anyway.
- **Unwind table:** it serves C++ exceptions. No function of `wlan` has a handler or cleanup entry, and no code or data refers to
  the table. (High) Our part takes its end, so the rest stays valid. A debugger could show wrong call stacks for functions in
  that part.
- **Variables:** between the end of `wlan`'s zeroed data and the end of that page. Nothing refers to it, and Atmosphere's loader
  zeroes it (`ldr_process_creation.cpp`). (High)

## Several versions

One IPS file per version of `wlan`, named after its module ID. Atmosphere picks the right one, so one download can hold all of
them. For each version:

1. Unpack its `wlan` from one's own console and compare the chip firmware. If that differs, the chip hooks must be found again too.
2. Find the hooks and functions, and check the structure offsets.
3. Add `driver/wlan-<version>.ld`, the hook places in `tools/wpa3_ips.py` and the test addresses in `driver/test/places.py`.
4. Run the emulator tests against it.

20.3.0 and 23.6.0 have the same chip firmware, so the versions in between most likely have it too. (Medium, not checked) A
version that nobody has checked must be refused, not guessed.
