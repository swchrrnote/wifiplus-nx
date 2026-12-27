# WPA3

**In short:** Horizon 20.3.0 already has most of the console-side pieces. The part that is missing sits between the driver
and the Wi-Fi chip, and Bruno St John's chip code fills that gap.

Builds examined: `nifm` `523d2c6e08d9be4b512ad20aa5628b7bb06d73c2`, `wlan` `f5c497999bf5524e86c76576a890a3066cc79e6f`.
Addresses are offsets in those builds.

## The path from settings to chip

| Step | State | Evidence |
|---|---|---|
| `nifm` understands WPA3 | Yes, as authentication type **8** with AES | `0xa2820`, `0x9d940`, `0xa2fc4` (High) |
| `nifm` passes on the real password | Yes, unchanged, up to 64 characters | `0xa2820` (High) |
| `wlan` accepts a WPA3 connection | **Blocked**: security mode 9 needs a flag that is only seen set to 0 | `0xe2f24` (Medium) |
| Supplicant can do WPA3 | **No**: Nintendo's glue sends it WPA3 settings, but the code that picks the security type has no SAE choice, and its RSN parser skips SAE | `0x15550`, `0x1ebf0`, `0x2c0f0` (High) |
| Driver starts the connection | **No**: it knows only the open, shared, LEAP and FT login types | `0x64870` (High) |
| Driver tells the chip to protect management frames | **No**: it never sends `mfp` or any SAE command | Search of the driver layer (Medium) |
| Chip does the WPA3 handshake | **No**: no SAE in the stock firmware | [firmware](firmware.md) (High) |

SAE is the WPA3 login handshake.

**Correction, 2026-12-27:** earlier versions of this page said the supplicant could be set up for WPA3. Only the settings
text is there; the feature is not compiled in.

**The trap at `0x64870`:** for an SAE-only request, the function frees its memory and returns 0, which means success,
without ever contacting the chip. So setting the flag at `+0x1d4` alone would give a connection that never happens.

## What Bruno's code provides

Read at `ba7e0fb`, in
[`drivers/SwitchWLAN/firmware/a3`](https://github.com/brunostjohn/ios-on-switch-lmao/tree/main/drivers/SwitchWLAN/firmware/a3):

- `sae.c`, `p256.c`: the handshake and its maths, run in small slices on the chip.
- `supplicant.c`: the key exchange that follows.
- `mfp.c`: protected management frames.
- `security.c`: links these to Nintendo's firmware functions at fixed addresses.
- One setting, `switch_sec_cfg` (192 bytes), carries the network name and password. The chip then does everything itself.

It targets the exact image inside our `wlan`, byte for byte. (High)

### What it costs

| Change | Effect on Horizon |
|---|---|
| Clears the NSC/ALOE keep-alive code | Horizon uses these commands, so sleep and wake need testing |
| Clears AP, 802.11u, traffic and station-monitor code | Local play uses AP mode, so it could break |
| Changes one memory-protection region | Needed to reuse the AP code area |

We don't need any of this. See [WPA3 without breaking sleep](wpa3_and_sleep.md).

## Proposed route

1. Patch the chip image in memory with a security-only build of Bruno's code. Leave out his AirDrop support.
2. In `wlan`, show WPA3-only networks to the rest of Horizon as ordinary WPA2, so mode 9 and the flag aren't needed. When
   connecting to one, send `switch_sec_cfg` and let the chip do the handshake.
3. When the chip reports success (event 46, ignored today), tell the supplicant that security is done. It already has a
   path for that: event `0x38` of its event handler, `0x3fa20`.
4. Leave `nifm` alone. Networks that offer both WPA2 and WPA3 keep using WPA2, exactly as today.

Steps 1 to 3 are built: see the [driver module](../../driver/README.md). It has never run on a console.

This needs the emuMMC-only [loader](emummc_loading.md) first. Nintendo's firmware is patched on the console and never
distributed.

## Open questions

These need a console:

- In which order does the chip send its events, and does the module cope with it?
- What does the screen say after a wrong password?
- Does Horizon reconnect by itself after sleep?

Answered in an emulator: every check in `nifm` and the supplicant accepts a network shown as WPA2. (High)

## Credit

The WPA3 chip code is by **Bruno St John** and licensed BSD-2-Clause-Patent. Service names and command numbers come from
**Switchbrew**. The analysis of `nifm` and `wlan` is our own. See [credits](../credits.md).
