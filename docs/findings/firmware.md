# Wi-Fi chip and firmware

## Chip

Broadcom/Cypress **BCM4356 rev A3** on PCIe: 2x2 802.11ac, up to 80 MHz, about 867 Mbit/s link rate. (High)

It is a "FullMAC" chip: its own firmware handles most of the Wi-Fi work, and the console sends it commands.

## Firmware image

| | |
|---|---|
| Version | 7.35.252.108 |
| Build CRC | `1be69227`, as printed in the image's own version text. It is not the CRC-32 of the whole file |
| SHA-256 | `32a16e7b4391ccd248d3677c17cde940f398aaaaa6163571fcbff2bbee026ade` |
| Size | 583,641 bytes |
| Used by | HOS 14.0.0 to 23.0.0, according to Switchbrew |

The console sends it to the chip at every start, so a changed copy is not permanent. The channel table is inside the
image, not a separate file. Confirmed on a console running 20.3.0. Whether 23.5.0 and 23.6.0 still use it is unchecked; `wlan` is not in those update lists.

## WPA3

The stock image has no SAE, the WPA3 handshake. (High)

Bruno St John's iOS driver adds it by patching this same image in memory and appending up to 45,056 bytes of code that
runs on the chip. That code does the handshake, the key exchange and protected management frames. The console sends it
one 192-byte message with the network name and passphrase.

**Risks for Horizon:** the patch reclaims memory from a keep-alive feature and disables other firmware functions, so
sleep and local play could break.

Source: [`drivers/SwitchWLAN/firmware/a3`](https://github.com/brunostjohn/ios-on-switch-lmao/tree/main/drivers/SwitchWLAN/firmware/a3),
read at `ba7e0fb`. The files checked are BSD-2-Clause-Patent; the repository as a whole is GPL-2.0-only.

## Never write to the chip

Its permanent memory (OTP, SROM, CIS) is shared by sysMMC and emuMMC. No code here may write to it.
