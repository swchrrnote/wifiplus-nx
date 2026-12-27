# WPA3 without breaking sleep

**State:** the chip code is [built and byte-checked](../components/wpa3_chip.md), and the
[driver module](../../driver/README.md) picks the sleep mode. A short sleep on WPA3
[works on an OLED](console_tests.md).

**In short:** Bruno St John's full chip patch would break Horizon's sleep, because it removes code Horizon uses. The
WPA3 part alone is small enough to add **without removing anything**.

## Why the full patch is a problem

Bruno's build is made for iOS. To make room for AirDrop and other extras, it switches off firmware features and reuses
their memory. Read at `ba7e0fb`, in `a3/image.h`, `a3/abi.h` and `a3/reclaim.c`:

| Removed | Horizon's use |
|---|---|
| NSC/ALOE code and data, 2,640 bytes | **Used:** `wlan` sends `nsc_subtypes`, `nsc_aloe_cfg`, `nsc_aloe_cancel` and others for low-power work. Their name table is inside the cleared area |
| AP code, 6,500 bytes | Local play runs in AP mode |
| Traffic management, 5,440 bytes | Use not found |
| 802.11u, 900 bytes, and station monitor, 656 bytes | `wlan` contains the name `sta_monitor` |

That frees 16,136 bytes. It also applies 34 "skip this call" patches and 11 fixed patches across the firmware.

## What WPA3 alone needs

The [WPA3-only build](../components/wpa3_chip.md) takes **12,820 bytes**, plus about 1.1 KB of working memory while
running: roughly 14 KB.

The chip's general memory pool is 194,812 bytes (`0x20e670` to `0x23df6c`). Taking 14 KB from its start leaves about 93%.
Bruno's full build is allowed 45,056 bytes, but that is a limit he set, not proof that Horizon can run on what remains.

## Rules for our version

1. **Remove nothing.** Leave out the reclaim code and the 34 + 11 patches.
2. **Hook only what WPA3 needs:** pool start, attach, early attach, frame receive, authentication send, key-message
   receive, and the three RSN element functions. That is 9 places, against more than 60 changes in the full build.
3. **Stay out of the way.** Bruno's hooks already call Nintendo's original function unless a WPA3 network is configured,
   so WPA2 and local play should take their normal path. (High, from `security.c`)

The full build also patches `0x1e8f44` to force success after replacing a Nintendo call. Ours keeps that call, so it
doesn't need the patch.

## Sleep itself

Horizon has two ways to sleep:

| Mode | What happens | With WPA3 |
|---|---|---|
| Normal | Disconnects; the driver is set up again on wake | Should work: it reconnects and does a new handshake |
| Wake-on-WLAN | Stays connected while the chip answers for the console | **Risky:** the driver hands its keys to the chip (`gtk_key_info`), but with WPA3 the chip made the keys and the driver never has them |

**Plan:** use normal sleep whenever the current network is WPA3, and leave WPA2 networks exactly as they are. The cost is
that background downloads during sleep may pause on WPA3. Real wake-on-WLAN support can come later.

**How:** Horizon asks for the wake-on-WLAN setting at one place, `0xe4620` in `wlan`. While a WPA3 network is in use, our
module answers "off" there. Nothing has been sent to the chip at that point, and Horizon then disconnects and sleeps
normally. (High, from the binary)

Normal sleep is already the usual case: Horizon stays connected only if a program registered a connection to keep. (High)

`support_wake_on_wlan` (19.0.0+, default true) already turns that mode off, which makes it a handy test switch. It applies
to every network and is shared with CFW sysMMC, so it isn't the final answer.

## Loading the bigger image

The firmware is reloaded when the driver sets the chip up, so the copy inside `wlan` must be the patched one. That copy is
583,641 bytes at `0x176a00`, directly followed by the calibration text, so there is no room to grow in place.

The 9 hooks are patched in that copy. Right after Horizon has written it to the chip, at `0x1000c4`, our module writes the
extra code behind it. If the chip's memory is not as expected, Wi-Fi doesn't start.

## Test order

1. **On the PC:** build the WPA3-only image and check every changed byte, and
   [test the handshake](../components/wpa3_test.md) in an emulator. Done.
2. **On the console, nothing configured:** WPA2, sleep and wake, local play. All must behave as before.
3. **WPA3 on, wake-on-WLAN off:** connect, sleep, wake, reconnect.
4. **WPA3 on, automatic choice of sleep mode.**

If step 2 fails, stop: the problem is the memory taken or the hooks, not WPA3.

## Open questions

- How much of the pool does Horizon really use at its peak, for example in local play?
- Does `wlan` have enough memory for a second firmware copy?

## Credit

The chip code, hook addresses and memory map are the work of **Bruno St John**
([source](https://github.com/brunostjohn/ios-on-switch-lmao/tree/main/drivers/SwitchWLAN/firmware/a3),
BSD-2-Clause-Patent). Sleep behaviour is partly from **Switchbrew's**
[WLAN services](https://switchbrew.org/wiki/WLAN_services) page. See [credits](../credits.md).
