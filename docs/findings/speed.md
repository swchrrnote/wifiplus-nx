# What limits the speed?

**In short:** the link runs at **20 MHz** instead of 80, because of a fault in Nintendo's `wlan`. It means to use 80 MHz on an
OLED, but never reads the option that says so. One changed instruction fixes that: on a console, WPA2 went from about 115 to
**204 Mbit/s** down and from 137 to **290** up ([results](console_tests.md)). WPA3 is still slow, see below.

## Measured

An OLED on HOS 20.3.0, channel 100, router on Auto up to 80 MHz, read from the chip with the
[diagnostic build](../../driver/README.md):

| Value | Result |
|---|---|
| Width | 20 MHz |
| `bw_cap` for 5 GHz | 1: only 20 MHz allowed. 7 would allow 80 MHz |
| Link rate | 173.3 Mbit/s both ways, the most that 20 MHz can carry |
| Failed or repeated packets | 0 |
| Best speed | 146 Mbit/s, 84% of the link rate |

So the radio link is excellent, only narrow. Switching the controllers off changed little: 117 instead of 101-106 Mbit/s
down, the same up. (High)

## The fault

`wlan` contains the program `wpa_supplicant` and starts it with six options (`0xef620`):

| | Normal console | With the debug setting `force_record_wpa_key` |
|---|---|---|
| 1 to 4 | name, `-iwlan0`, `-D...`, `-C...` | the same |
| 5 | **an empty text** | `-K` |
| 6 | `-pprod_model=aula` on an OLED | the same |

The option parser (`0x118580`) stops at the first item that doesn't start with `-`. That is the empty fifth one, so the
sixth is never read. The driver doesn't learn that it runs on an OLED and allows only 20 MHz (`0x6c030`). (High: Nintendo's own
code in an emulator, and `bw_cap` on a console)

Leave the debug setting alone. By its name, it records Wi-Fi keys.

## The fix

`tools/wlan_patch.py --80mhz` swaps options 5 and 6, so the model comes first and the empty text last:

| Address | Original | New |
|---|---|---|
| `0xef7a4` | `stp x9, x8, [sp, #0x20]` | `stp x8, x9, [sp, #0x20]` |

In the emulator, from the options to the requests to the chip (`driver/test/width.py`):

- One request changes: `bw_cap` for 5 GHz goes from 1 to 7 when the console joins networks.
- Local play, the other modes and other models send the same as before.

## Slow on WPA3

At 80 MHz, WPA3 reached only 30-50 Mbit/s with the same link rate, and idle pings took up to 104 ms. That speed is typical
when each packet is sent on its own instead of many packed together (A-MPDU). With WPA3, the messages that switch packing on
must be encrypted, so a fault there would explain it. [Three rounds](console_tests.md) fit that, but don't prove it. (Medium)

**Cause:** the firmware's receive function for such messages (`0x19a58c`) drops every encrypted one except logins
(`0x19a9c4`). Nintendo's firmware was built without support for them. So the router's answers about packing never arrive.
(High for the drop: read in the firmware and counted on a console)

On a console, the diagnostic build (`chip/rxlog.c`) counted **50 of these messages, all dropped**, and the hardware had not
decrypted any. The first four are 59 bytes long. That is what a request to start packing takes: 6 bytes of radio header, 24
of address header, 8 for the encryption header, 9 of content, 8 for the signature and 4 for the checksum. The router repeats
it and never gets an answer.

**The fix** ([`chip/pmf.c`](../components/wpa3_chip.md#protected-management-frames)) decrypts these messages in our chip code,
checks their signature and counter, and hands them on. On a console it decrypted
[all 1,296 messages](console_tests.md), but **WPA3 is still as slow**.

**The second half: our own answers go out unencrypted,** and the router ignores them. This showed in the chip's built-in ROM,
which we [copied from a console](../components/probe.md#chip-rom-copy):

- The ROM's function for queueing a management frame (`0x28a80`) encrypts protected ones (`0x28adc` calls `0x5d24c`, named
  `wlc_mfp_tx_ucast` in its messages).
- Nintendo's firmware redirects that function to its own copy at `0x197754`. **The copy lacks this step.**
- The ROM also marks the router as one that uses PMF when the connection is accepted (`0x3f466`). The firmware's copy of that
  function doesn't. The switch for PMF is read in 50 places of the ROM and in none of the firmware.

(High: read in the code, and reproduced by running the real ROM and firmware in an emulator)

So the chip was made with PMF, and the firmware update for it was built without. The fix sets the mark and calls the ROM's own
function again. In the emulator, the frames then match the 802.11 standard byte for byte. Not yet run on a console.

## What limits WPA2 now

The next limits are likely to be in receiving:

- **Small buffers:** at 80 MHz, one download reached 108 Mbit/s with the default 64 KiB and 204 with 1 MiB.
- **UDP download** loses a third to a half of the packets even at 100 Mbit/s, so the receive path has little to spare.
- `wlan` uses one 90-frame queue and a low-priority thread for receiving (`0xe9ef0`, `0xe986c`).

Bruno St John reports about 330 Mbit/s on the same chip with his own driver (Low, not published yet).

## Ruled out

| Suspect | Why |
|---|---|
| The country profile | The firmware's own code allows 80 MHz for every profile (High) |
| The join command | It names a 20 MHz channel, but Bruno St John's driver does the same (Medium) |
| Bluetooth | Little difference with the controllers off (Medium) |
| The PCIe connection to the chip | More than ten times faster (High) |
