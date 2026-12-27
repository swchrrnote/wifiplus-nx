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
| `chip/pmf.c` | Decrypts the router's protected management frames | GPL-2.0-only |
| `chip/rxlog.c` | Diagnostic build only: records those frames | GPL-2.0-only |
| `chip/romdump.h` | ROM reader build only: what it is asked and answers | GPL-2.0-only |
| `chip/wpa3.ld`, `chip/Makefile` | Build | GPL-2.0-only |
| `tools/chip_patch.py` | Adds the code to a firmware copy | GPL-2.0-only |

## Protected management frames

With WPA3, the router encrypts some management messages, among them its requests and answers for packing frames together
(A-MPDU). The firmware's receive function (`0x19a58c`) drops every encrypted one except authentication, which leaves
WPA3 [slow](../findings/speed.md). `pmf.c` decrypts them before that function sees them.

**Handled:** action, deauthentication and disassociation frames that are addressed to us by the current WPA3 router, are
whole in chip memory, use key id 0 and carry 2 to 512 bytes of content. CCMP-128 is done in software (IEEE 802.11
12.5.3). The MIC and the packet number must be right. Only then is the frame rewritten: the content moves to where the
CCMP header was, the MIC is left out, and the Protected bit is cleared. Everything else goes on exactly as it arrived,
and the firmware drops and counts it as before.

**Key:** the linker sends `a3/security.c`'s call to `switch_a3_wpa_plumb_tk` through `pmf.c`, which keeps the expanded
pairwise key and the router's address. A new key replaces them and restarts the packet number check. The same key
installed again does not. A new setting, clearing it and `down` wipe them. The diagnostic record holds no key.

**Known gap:** an unencrypted deauthentication, disassociation or robust action frame is still accepted while PMF is
active, as before. PMF is meant to reject these, so a nearby attacker can still disconnect the console.

**Our own frames:** the chip's ROM can encrypt them, but the firmware replaces two ROM functions with copies that leave
out what starts it ([how this was found](../findings/speed.md#slow-on-wpa3)). `pmf.c` puts both back. When the WPA3 key is
installed it sets the PMF flag of the network and of the router (`0x200`), so that the ROM leaves room for the CCMP header.
When such a frame is queued, it calls the ROM's own function (`0x5d24c`). A frame that can't be encrypted is freed, not sent.
Other frames, and WPA2, don't have the mark and go the usual way.

The ROM marks every action frame, also the few that the standard leaves unencrypted (public, HT and VHT ones). That is how
the chip's maker wrote it. If a router ignores a change of channel width or power saving on WPA3, look here first.

SA Query has no handler in the firmware's RAM code, so decrypting it does not by itself get it answered.

**Cost:** about 70,000 instructions for a typical request, and up to 830,000 for the largest accepted frame. Someone nearby
can send false frames to waste this time, but can't change anything with them.

**Known gap in the login code:** if the firmware ever logs in again by itself, without a new setting from the driver, the
key exchange that follows is not answered. The driver sends a new setting before every connection, so this should not occur.

**State:** passes the emulator test (`chip/test/pmf.py`), including the example in the 802.11 standard (M.9.2). Reviewed
separately. The handling of deauthentication and disassociation after decryption is in the ROM, which the emulator doesn't
have. On a console it
[decrypted all 1,296 messages](../findings/console_tests.md), but WPA3 did not get faster. The encryption of our own frames passes a test with the chip's real ROM
(`chip/test/pmf_tx.py`), and has not run on a console yet.

## Size

| | Bytes |
|---|---|
| Our code and data | 14,940 (diagnostic build 16,108, ROM reader 16,228) |
| Limit we set | 16,384 |
| Working memory while running | about 1,100, plus short-lived packet buffers |
| Chip memory pool | 192,692 |

That is about 8% of the pool. Decrypting adds at most 272 bytes of stack on the receive path.

## Every change to the original firmware

Eleven places, 44 bytes. Nothing is removed.

| Address | Type | Leads to | Purpose |
|---|---|---|---|
| `0x1e006c` | Call | `wpa3_heap_init` | Start the memory pool after our code |
| `0x1e8f3a` | Call | `wpa3_early_attach` | Set up protected management frames, **then run the original call** |
| `0x1e9b8e` | Jump | `wpa3_attach` | Start our code once the driver is ready |
| `0x1a7d0c` | Call | `switch_a3_rx_entry` | Pick up the router's handshake replies |
| `0x1a6c8c` | Call | `switch_a3_auth_tx_hook` | Start the WPA3 handshake |
| `0x19bf52` | Call | `switch_a3_eapol_rx_hook` | Handle key messages |
| `0x19d180` | Jump | `pmf_entry` | Decrypt protected management frames, **then go on to `0x19a58c`** |
| `0x1977d4` | Call | `pmf_tx_entry` | Encrypt our own protected frames, **then call `0x1a360`** |
| `0x1ea03c` | Pointer | `switch_a3_rsn_build_hook` | Security details in the join request |
| `0x1ea040` | Pointer | `switch_a3_rsn_calc_hook` | Their size |
| `0x1ea054` | Pointer | `switch_a3_rsn_parse_hook` | Read the router's security details |

**Difference from Bruno's build:** at `0x1e8f3a` he replaces Nintendo's call and makes the firmware treat it as
successful. We make both calls, so no extra patch is needed there. His other patches are for iOS features and are left
out.

## Diagnostic build

`make` also builds `wpa3-diag.elf`, for the driver's diagnostic build. It has the same hooks. It also records encrypted
management messages as they arrive (`rxlog.c`), and counts how many were decrypted, had a wrong MIC, were repeats or
were not handled. Of the block ack frames it decrypted (ADDBA request and response, DELBA), it keeps the first four
and the last four: up to 9 bytes of content and the chip's timer. It keeps no addresses and no key. Tests:
`chip/test/rxlog.py`, `chip/test/pmf.py`.

## ROM reader build

`make` also builds `wpa3-rom.elf`, the diagnostic build with one addition: a get of `switch_sec_cfg` with the argument
`{magic, address, length}` returns that part of the chip's ROM. Address and length must be multiples of 4, the length
4 to 1024, and all of it below `0xB0000`. It only reads. It exists to copy the ROM once, for study on your own PC, with
the [probe](probe.md#chip-rom-copy). The copy is Cypress's code: never share or commit it. Test: `chip/test/rom.py`.

The ROM is taken to be `0xA0000` bytes (640 KiB). `ios-on-switch-lmao` reads that size from the chip's bank registers
(Medium). The driver stops there, because reading past the end may stop the chip.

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
| Changes outside the eleven hooks | None |
| Hook targets, read back with `objdump` | All correct |
| Wrong firmware file | Refused |
| Handshake, keys and wrong passwords | Pass in the [emulator test](wpa3_test.md) |
| Running on a console | [WPA3 connects](../findings/console_tests.md) on an OLED |

## If something is wrong on the chip

- The patched firmware is only in the chip's memory. It is gone when the chip restarts, so it can't brick the console.
- If the memory pool isn't where we expect, our code stops the chip, which should show up as Wi-Fi not starting.
- If our setting can't be registered, it doesn't exist, and the console side can tell WPA3 is unavailable.
