# WPA3 driver module

`driver/` builds `subsdk0`, a small module that runs next to a patched copy of Nintendo's `wlan` (system 20.3.0). It
gives the network password to the [WPA3 code in the Wi-Fi chip](../docs/components/wpa3_chip.md) and tells Horizon that
WPA3-only networks are ordinary WPA2 ones.

**State:** [works on an OLED](../docs/findings/console_tests.md) with WPA2 and WPA3. Local play is untested.

## How it works

1. When the chip starts, the module writes the WPA3 code behind the firmware in chip memory.
2. A network that offers only WPA3 looks like WPA2 to `nifm` and to the supplicant inside `wlan`.
3. Just before joining it, the module sends the name and password to the chip. The chip does the handshake.
4. The chip reports success or failure, and the module passes that on. It takes a success only if the chip, asked
   again, says that its keys are in place.
5. While such a network is used, sleep takes Nintendo's normal path: disconnect, and connect again after waking up.

Networks that offer WPA2, or both WPA2 and WPA3, use Nintendo's own path. The same requests go to the chip in the
same order. The exception comes after a WPA3 network: two extra requests turn WPA3 off. They are sent with the first
join of any other kind (WPA2, mixed, WEP, open), or when a mode is opened, such as hosting local play.

## Build

Needs devkitA64, and the [chip code](../docs/components/wpa3_chip.md#building) built first. In the devkitPro MSYS2
shell:

```sh
export DEVKITA64=/opt/devkitpro/devkitA64
cd driver
make
```

The build stops if the module would need relocation or constructors, because nothing would run them.

It also makes `ips-20.3.0.elf` and `ips-23.6.0.elf`, the same code placed inside `wlan`, for the
[WPA3 IPS file](../docs/components/wpa3_ips.md).

## Patch

Needs `main` from your own console's `wlan` ExeFS, still compressed:

```sh
py -3 tools/wlan_patch.py main driver/build/subsdk0.elf ../wlan_output
```

It writes `main` and `subsdk0`. It checks the module ID, the SHA-256 of each part and the original bytes at every place,
refuses anything else, and never overwrites a file. Use an output folder outside this repository, as above.

**Always copy `main` and `subsdk0` together.** `main` jumps to fixed places in one build of `subsdk0`, so files from two
runs can crash `wlan`. Both carry the same 16-byte pair ID in their header (offset `0x6c`), which a loader can compare.

**Never share or commit the output.** It contains Nintendo's and Cypress's code.

### Diagnostic build: real width, link rate, WPA3 and packet aggregation

The build also makes `subsdk0-diag.elf`. Used instead of `subsdk0.elf`, it lets the [probe](../docs/components/probe.md)
read the real channel width, link rates and retries from the chip, whether the connection is secured with WPA3, and the
chip's A-MPDU counters (how many packets go in one transmission).

- It answers command 120 of the `wlan` service, which has no code behind it in the original and always fails.
- It only reads, only when asked, and only while connected to a router. If the chip doesn't answer the first request, it
  sends no more. The router's address is left out.
- Page 7 of its 19 is the chip code's status (`struct switch_a3_sec_status`: flags and counters, no address and
  no key) as the chip gives it, then the chip's `wpa_auth`.
- Page 8 holds 9 numbers from the text of the chip's `dump ampdu`: `txampdu`, `txmpdu`, `rxampdu`, `rxmpdu`,
  `txaddbareq`, `rxaddbaresp`, `rxaddbareq`, `txaddbaresp`, `noba`. A name must match as a whole word. None of the rest
  of the text is sent. `failed` has a bit for each number not found, all of them if the chip refused the request.
- The names are Broadcom's, as `ios-on-switch-lmao` uses the first four. They are not in the chip image we have (its
  dump code is most likely in ROM), so whether this chip answers, and with these names, is untested (Low).
- That request has a 1500-byte buffer. `wlan` passes it on in a request buffer of 8200 bytes, asks for at most 2008
  bytes back, and copies no more than the length asked for (High, from the disassembly).
- `main` differs from the normal build in two instructions: `0xe5c24` leads to `hook_link_report`, and `0x62dec` to
  `hook_set_mode_diag`, which goes on to `hook_set_mode`.

Tested with `driver/test/diagnostics.py`, which takes the status from the real chip code in the emulator, and
`emulate.py` passes on it too. It [works on an OLED](../docs/findings/console_tests.md).

### ROM reader build: a one-time copy of the chip's ROM

The build also makes `subsdk0-rom.elf`, used the same way with `chip/build/wpa3-rom.elf`:

```sh
py -3 tools/wlan_patch.py main driver/build/subsdk0-rom.elf ../wlan_rom_output
```

- Command 120 then answers with the chip's ROM instead of the link report: a magic number, the offset and 36 bytes.
  The driver asks the chip for 1008 bytes at a time, goes on by one page per call and starts again after the last one.
- It takes no input (the original command has none), so it starts at 0 when a mode is opened.
- If the chip does not answer a part, the reply says so with that offset, and the next call tries it again.
- It stops at `0xA0000`, the ROM size `ios-on-switch-lmao` reads from the chip (Medium).
- The [probe](../docs/components/probe.md#chip-rom-copy) writes the copy to the SD card. It is Cypress's code: never
  share or commit it. Go back to the normal or diagnostic build afterwards.

Tested with `driver/test/rom.py` and `emulate.py`, and used once on a console.

### Option: 80 MHz

```sh
py -3 tools/wlan_patch.py --80mhz main driver/build/subsdk0.elf ../wlan_output
```

Off by default. It [works on an OLED](../docs/findings/console_tests.md) and repairs a [fault in the original](../docs/findings/speed.md) that keeps
an OLED at 20 MHz on 5 GHz. One instruction changes, at `0xef7a4`. Other models are not affected. Tested with
`driver/test/width.py`. It can be combined with the other options.

### Option: channels 149-165

```sh
py -3 tools/wlan_patch.py --channels-149 main driver/build/subsdk0.elf ../wlan_output
```

Off by default. A console with factory code `U1` can then see and join 5 GHz channels 149-165 at up to 7.5 dBm, but not
host local play there. Nintendo does not declare these channels for the EU OLED: using them is your own responsibility,
and local rules apply. It [works on an OLED](../docs/findings/console_tests.md). The channel lists of other factory codes do not change.
Details: [channels 149-165](../docs/components/channel_patch.md).

## Every change to `main`

| Address | Original | Leads to | Purpose |
|---|---|---|---|
| `0x2a68c` | `bl 0x2c0f0` | `hook_parse_rsn` | Security details, for the status text |
| `0x2a768` | `bl 0x2c0f0` | `hook_parse_rsn` | Security details, for the protection check |
| `0x3e7a8` | `bl 0x2c0f0` | `hook_parse_rsn` | Security details, for the network choice |
| `0x34cb0` | `b 0x2c0f0` | `hook_parse_rsn` | Security details, for everything else |
| `0x22eb0` | `stp x29, x30, [sp, #-48]!` | `hook_receive_eapol` | Keep WPA3 key messages from the supplicant |
| `0x17af0` | `bl 0x117dc0` | `hook_scan_copy` | Network list for `nifm` |
| `0x6299c` | `bl 0x64870` | `hook_associate` | Connect |
| `0x629bc` | `b 0x64870` | `hook_associate` | Connect, second try |
| `0x665ac` | `bl 0x67270` | `hook_before_join` | Last step before the join command |
| `0x62dec` | `bl 0x6b6a0` | `hook_set_mode` | A mode is opened: turn WPA3 off |
| `0x62d80` | `bl 0x61040` | `hook_chip_event` | Events from the chip |
| `0xe4620` | `bl 0xdf640` | `hook_wake_on_wlan` | Choice of sleep mode |
| `0x1000c4` | `bl 0x107a00` | `hook_firmware_loaded` | Write our chip code after the firmware |
| `0xefe50` | `bl 0xb1130` | `hook_host_frequency` | Only with `--channels-149`: no hosting from 5745 MHz |

The two calls of the parser at `0x96070` and `0x961b0` stay as they are: they check clients while the console hosts a
network. The other nine changes are the hooks in the chip firmware, patched in the copy inside `main`. They are listed
in [WPA3 chip firmware](../docs/components/wpa3_chip.md). With `--channels-149`, nine more bytes of the firmware change,
listed in [channels 149-165](../docs/components/channel_patch.md#what-changes).

## Limits

- Passwords of 8 to 63 characters. A 64-digit hex key can't be used with WPA3, so that join is refused.
- Only AES (CCMP) networks with the standard management cipher. Others stay unsupported, as in the original.
- Routers that allow only the newer H2E handshake (they list rate byte `0xfb`) are shown in the list but not chosen.
- If the chip's memory is not as expected, Wi-Fi fails to start instead of running half-patched firmware.

## Tested

```sh
py -3.12 driver/test/emulate.py main driver/build/subsdk0.elf chip/build/wpa3.elf
```

This runs the real, patched `wlan` code. Requests to the chip, memory allocation and some supplicant functions are
replaced by simple versions. The groups run in up to four processes.

| Area | What |
|---|---|
| Start-up | `wlan`'s own start-up code finds and accepts the module |
| Firmware | Chip memory equals the output of `chip_patch.py`, byte for byte. Unexpected memory fails cleanly |
| Security details, network list | 4,000 normal and damaged cases, against the original and a second implementation |
| Hosting | Clients are judged as in the original |
| Connecting | WPA2, mixed, WEP, WPA3, H2E, bad passwords, network changes, mode changes, a failure at every step |
| Whole path | Network choice, security choice, join, association and success with one set of objects |
| Events, key messages, sleep choice | Good, bad, late, early, unconfirmed and foreign ones |
| With the chip code | The message goes to the real chip code, which connects to the simulated router |
| Patch tool | Unknown or damaged input, pair ID, failed writes |
| Channels 149-165 | Option off and on, firmware bytes, hosting, joining, scanning, the firmware's regulatory code |
| Deliberate faults | 20 faults, each noticed |

## Not tested

- Local play, above all hosting after a WPA3 connection.
- More than one router, long sleep, and long use.
- Routers with unusual WPA3 settings.

## Credit

The chip code and the message format (`chip/a3/sec_wire.h`) are by **Bruno St John**, BSD-2-Clause-Patent. The module
and file formats (NSO, MOD0) are documented by **Switchbrew**. See [credits](../docs/credits.md).
