# WPA3 chip firmware

`chip/` holds the code that adds WPA3 to the Switch's Wi-Fi chip. `tools/chip_patch.py` puts it into a copy of the
firmware on the PC.

**State:** builds, every changed byte is checked, and it passes the [emulator test](wpa3_test.md). It
[works on an OLED](../findings/console_tests.md).

The WPA3 code itself is by **Bruno St John**, from
[ios-on-switch-lmao](https://github.com/brunostjohn/ios-on-switch-lmao). This project cuts it down to WPA3 only and
connects it in a way that keeps Nintendo's features. Background: [WPA3](../findings/wpa3.md) and
[WPA3 without breaking sleep](../findings/wpa3_and_sleep.md).

## What it does

The console sends the chip one setting, `switch_sec_cfg`, with the network name and password. The chip then does the
WPA3 handshake, the key exchange and protected management frames by itself. Until that setting is sent, the hooks pass
everything to Nintendo's original code.

## Files

| Path | What | License |
|---|---|---|
| `chip/a3/` | Bruno's files, **unmodified**, commit `ba7e0fb` | BSD-2-Clause-Patent |
| `chip/boot.S` | Start-up hooks. Two adapted from Bruno's `bootstrap.S`, one new | BSD-2-Clause-Patent |
| `chip/main.c` | Registers the setting with the firmware | GPL-2.0-only |
| `chip/wpa3.ld`, `chip/Makefile` | Build | GPL-2.0-only |
| `tools/chip_patch.py` | Adds the code to a firmware copy | GPL-2.0-only |

## Size

| | Bytes |
|---|---|
| Our code and data | 12,820 |
| Limit we set | 16,384 |
| Working memory while running | about 1,100, plus short-lived packet buffers |
| Chip memory pool | 194,812 |

That is about 7% of the pool.

## Every change to the original firmware

Nine places, 32 bytes. Nothing is removed.

| Address | Type | Leads to | Purpose |
|---|---|---|---|
| `0x1e006c` | Call | `wpa3_heap_init` | Start the memory pool after our code |
| `0x1e8f3a` | Call | `wpa3_early_attach` | Set up protected management frames, **then run the original call** |
| `0x1e9b8e` | Jump | `wpa3_attach` | Start our code once the driver is ready |
| `0x1a7d0c` | Call | `switch_a3_rx_entry` | Pick up the router's handshake replies |
| `0x1a6c8c` | Call | `switch_a3_auth_tx_hook` | Start the WPA3 handshake |
| `0x19bf52` | Call | `switch_a3_eapol_rx_hook` | Handle key messages |
| `0x1ea03c` | Pointer | `switch_a3_rsn_build_hook` | Security details in the join request |
| `0x1ea040` | Pointer | `switch_a3_rsn_calc_hook` | Their size |
| `0x1ea054` | Pointer | `switch_a3_rsn_parse_hook` | Read the router's security details |

**Difference from Bruno's build:** at `0x1e8f3a` he replaces Nintendo's call and makes the firmware treat it as
successful. We make both calls, so no extra patch is needed there. His other patches are for iOS features and are left
out.

## Diagnostic build

`make` also builds `wpa3-diag.elf`, for the driver's diagnostic build. It has one more hook, at `0x19d180`, which counts
encrypted management messages (`rxlog.c`). It changes nothing in how they are handled and keeps no addresses. Test:
`chip/test/rxlog.py`.

## Building

Needs devkitARM. In the devkitPro MSYS2 shell:

```sh
export DEVKITARM=/opt/devkitpro/devkitARM
cd chip
make
```

Then, to check it against a firmware image you supply:

```sh
py -3 tools/chip_patch.py firmware.bin chip/build/wpa3.elf out.bin
```

The tool checks the image's SHA-256 and the original bytes at each hook, refuses anything else, and never overwrites a
file. **Never share or commit its output:** it contains Nintendo's and Cypress's firmware.

## Checked so far

| Check | Result |
|---|---|
| Input is the image from our own console | Yes, byte for byte |
| Changes outside the nine hooks | None |
| Hook targets, read back with `objdump` | All correct |
| Wrong firmware file | Refused |
| Handshake, keys and wrong passwords | Pass in the [emulator test](wpa3_test.md) |
| Running on a console | [WPA3 connects](../findings/console_tests.md) on an OLED |

## If something is wrong on the chip

- The patched firmware is only in the chip's memory. It is gone when the chip restarts, so it can't brick the console.
- If the memory pool isn't where we expect, our code stops the chip, which should show up as Wi-Fi not starting.
- If our setting can't be registered, it doesn't exist, and the console side can tell WPA3 is unavailable.
