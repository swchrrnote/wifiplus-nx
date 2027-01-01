# Better Wi-Fi for Horizon OS on Switch OLED: research and plan

Status, 31 December 2026: **WPA3 works on an OLED** ([first test](docs/findings/console_tests.md)).

| Part | State |
|---|---|
| Loader that works on emuMMC only (Phase 3) | Works, [page](loader/README.md) |
| Channels 149-165 (Phase 4) | Works, optional, [page](docs/components/channel_patch.md) |
| WPA3 (Phase 6) | Works; local play untested, [page](driver/README.md) |
| Speed (Phase 5) | 80 MHz works and doubles the speed on WPA2. WPA3 is still slow; the cause is found and a fix is being tested, [findings](docs/findings/speed.md) |
| IPS files, for 20.3.0 and 23.6.0 | The [channel file](docs/components/ips_patch.md) for 23.6.0 works on a console. The one for 20.3.0 and [WPA3](docs/components/wpa3_ips.md) pass the emulator tests only |

**Direction since 31 December 2026:** IPS files are what we build for. They need no loader, so there will be no merged build with
Horizon-OC. Our own loader stays for tests and for emuMMC only. Bruno St John's repository has no newer Wi-Fi code than the
`ba7e0fb` we use (checked that day).

Next: test the WPA3 speed fix on a console, then the IPS files, then other system versions.

The rest of this page is the original plan.

Target: Switch OLED (HEG-001), Atmosphere, emuMMC only.

## 1. Recommendation

**Patch Nintendo's Wi-Fi driver first. Don't start by writing a new one.**

The research points to three separate problems, and only one needs new driver-level code:

| Goal | What seems to block it | Fix to try | Difficulty |
|---|---|---|---|
| More channels | Nothing on the tested OLED: 100-140 already work or are allowed | None needed; Phase 4 is on hold | - |
| More speed | Most likely a 20 MHz channel width ([test](docs/findings/measurements.md)), then a separate download limit | Enable 80 MHz, then tune | Low to medium |
| WPA3 | Not in the Wi-Fi chip's firmware at all | Port Bruno's on-chip WPA3 code | High |

A full replacement would also have to re-create local multiplayer, sleep, wake and three private Nintendo
services whose layouts change between system versions. It stays as a fallback (Phase 7).

## 2. What the research found

Confidence: **High** = read in source, binary or an official document. **Medium** = strong inference.
**Low** = user reports.

### Hardware

- The OLED uses a Broadcom/Cypress **BCM4356 rev A3**: 2x2 802.11ac, up to 80 MHz, about 867 Mbit/s link rate. (High)
- Nintendo's EU leaflet declares 5180-5320 MHz and 5500-5700 MHz for the OLED: **channels 36-64 and 100-140**. (High)
- "Channel 46" is most likely the centre of a 40 MHz pair (44+48), not a channel of its own. (Medium)

### Firmware

- The chip loads its firmware from the console at every start. Switchbrew lists the **same build from HOS 14.0.0 to
  23.0.0**: 7.35.252.108, build CRC `1be69227`. (High)
- Bruno's iOS driver uses that exact Nintendo image, so his chip-side patches target the firmware Horizon runs. (High)

### Channels

I decoded the regulatory table inside that firmware. It is a reverse-engineered format, but the 7.5 dBm entries match
the OLED's declared power, which supports the decoding.

| Profile | 5 GHz channels | Power limit | Note |
|---|---|---|---|
| `E0/0` (Europe) | 36-140 | 15 dBm | Right channels, **too much power for an OLED** |
| `XT/1` to `XT/3` | 36-64 | 7.5 dBm | Not used by the tested OLED, which connects on 100 |
| `JP/1` | 36-140 | 7.5 dBm | EU channel range at OLED power, but a Japanese profile |
| `US/1` | 36-116, 132-140, 149-165 | 7.5 dBm | Includes channels not declared for the EU |

- So 100-140, including 120, is already supported by the firmware. (High for the table, untested on air)
- Horizon builds an allowed-channel list in the `wlan` module, and `nifm` reads it through `GetAllowedChannels`. (High)

### Speed

- Two user reports give OLED link rates of 156 and 173.3 Mbit/s: exactly the top rates for a **20 MHz** channel. (Low)
- HOS 21.0.0+ has a setting named `force_enable_80mhz_support`, default **false**. Its effect is undocumented. (High that
  it exists)
- One user got only 101 Mbit/s over wired LAN, so Horizon's network stack may be a second limit. (Low)
- A new driver is not automatically faster: `nxk`'s from-scratch driver measured 33-44 Mbit/s on a real (Erista) console. (High)
- Bruno has not published his speed work yet. 350 Mbit/s is treated here as his unpublished result.

### WPA3

- Nintendo lists WPA3 for Switch 2 only. The stock firmware has no SAE (the WPA3 handshake) support. (High)
- Bruno adds it by patching the firmware in memory and appending up to 44 KB of code that runs **on the chip**. It does
  the SAE handshake, the key exchange and protected management frames. (High)
- The host sends it one 192-byte message with the network name and passphrase. (High)
- The files I checked are BSD-2-Clause-Patent, which allows reuse here. (High)

## 3. How it loads only on emuMMC

**The `emummc-overclocking` method does not transfer directly.** That KIP is injected into Nintendo's storage process by
a feature hekate and fusee have only for that process. `wlan` is a normal system module (`0100000000000016`), started
after the SD card is ready.

**Two traps:**

- Files in `/atmosphere/contents/` or `/atmosphere/exefs_patches/` **also load on CFW sysMMC**.
- Holding L does **not** bypass a system module override.

**Design: three independent locks**, using a custom Atmosphere `loader.kip` (the technique Horizon-OC uses):

1. Only the emuMMC boot entry in hekate references our loader.
2. The loader asks the secure monitor whether emuMMC is active before doing anything.
3. Our files live in a private folder that stock Atmosphere never reads.

It also checks the exact `wlan` build ID and falls back to Nintendo's module on any mismatch, or if a
`disable` file is on the SD card.

```ini
[CFW emuMMC + Wi-Fi mod]
pkg3=atmosphere/package3
kip1=atmosphere/kips_emummc/loader.kip
emummcforce=1

[CFW emuMMC safe]
pkg3=atmosphere/package3
emummcforce=1

[Stock sysMMC]
pkg3=atmosphere/package3
stock=1
emummc_force_disable=1
```

- **Never put this loader in `/atmosphere/kips/`.** fusee loads everything there, for sysMMC too.
- **Horizon-OC conflict:** its `hoc.kip` is also a loader, and only one can run. Using both needs a merged build.
- The loader must be rebuilt for each Atmosphere release.

## 4. Safety

### Brick risk

Nothing in this plan writes to internal storage. A bad build should mean a failed boot or no Wi-Fi, fixed by choosing the
"safe" entry or deleting files from the SD card.

emuMMC separates **storage, not hardware**: the Wi-Fi chip is the same physical part. So these are banned from the code:

- Any write to the chip's permanent memory (OTP, SROM, CIS).
- Any voltage or power-chip change.
- Raising transmit power above the OLED's declared 15 dBm (2.4 GHz) and 7.5 dBm (5 GHz).
- Using the public switchroot calibration file. Its power values are not confirmed for an OLED; use the console's own.
- Editing PRODINFO. A Reddit guide changes channels that way, but we can override the value in memory instead.

### Ban risk

No one can promise a modified console won't be banned. To reduce the risk:

- Keep this emuMMC offline from Nintendo, with no linked account.
- Block Nintendo's servers in `/atmosphere/hosts/emummc.txt`, and consider `blank_prodinfo_emummc=1`.
- Atmosphere's default blocking covers only some telemetry servers, so it is not enough alone.
- `wlan` can file error reports, so crashes during testing are another reason to stay offline.

### EU radio rules

- Channels 52-64 and 100-140 are shared with radar. The console must **only listen** there until it hears a router, and
  leave when the router says so.
- Never host local play on those channels. That needs radar detection the console lacks.
- Channels 149-165 are not declared for the OLED in the EU, so they stay off.
- The profile is fixed in the build, not a user-facing country menu.

## 5. Work plan

Each phase ends in a check. If it fails, stop there instead of building on it.

### Phase 0: Safety net and tools

- Back up NAND, PRODINFO and the emuMMC, and store them off the console.
- Set up the three boot entries and test each with no custom files.
- Build an **unmodified** Atmosphere loader and boot it from the emuMMC entry.

**Check:** all entries boot, and the self-built loader behaves like the stock one.

### Phase 1: Measure

A small read-only homebrew app plus router-side readings:

- Allowed channels, console country codes, Wi-Fi firmware version, link rate and signal.
- Channel width as the router reports it, with the router on channel 36 at 80 MHz.
- Speed over Wi-Fi and wired LAN (`tools/speedtest.py`, no iperf3 needed), to separate radio limits from network-stack limits.
- Then, one at a time, the two undocumented settings (HOS 21.0.0+): `force_enable_80mhz_support` and
  `wlan_regulatory_domain_by_user`. Accepted values for the second are unknown, so Phase 2 may have to come first.

`system_settings.ini` is shared with CFW sysMMC, so boot sysMMC only as stock while testing these.

**Check:** we know the real channel list, width and bottleneck. A setting may already solve part of this.

### Phase 2: Take apart Nintendo's `wlan` module

Dump it from your own console, then find:

- Where the country profile and channel list are chosen.
- Where channel width is set.
- Where the firmware image sits, and whether it is byte-identical to the 14.0.0 one.
- Whether `Connect` receives the **passphrase** or an already derived key. WPA3 can't work from the derived key.
- The module's memory limits and permissions.

**Check:** every item located, or a documented reason why not.

### Phase 3: Build the emuMMC lock

Use the custom loader to serve Nintendo's **unmodified** `wlan` from the private folder.

**Check:** it loads on emuMMC, never on sysMMC, and each fallback works (wrong build, `disable` file, missing file).

### Phase 4: Channels

- Select the EU profile with a hard 7.5 dBm cap, and read the power back from the chip to confirm it.
- If the cap can't be proven, stop. Don't ship `E0/0` uncapped.
- Confirm listen-only scanning on radar channels, and that local play stays off them.

**Check:** connects on 36, 52, 100 and 120, follows a router's channel change, and local play still works.

### Phase 5: Speed

- Turn on 80 MHz and re-measure.
- If still slow, tune in this order: power saving, buffer counts, interrupt batching, thread priority, socket buffers.
- Re-check Bruno's repository first, in case his speed work is out.

**Check:** first target 200 Mbit/s in iperf3 at close range; 350 is the stretch goal. Installs to SD may stay slower.

### Phase 6: WPA3

- Build a security-only version of Bruno's chip code, without his AirDrop support.
- Make the loader apply it to the console's own firmware in memory. We never distribute Nintendo's firmware.
- Pass the passphrase to the chip, and stop Horizon's own key exchange from competing with the chip's.
- Show WPA3 networks to Horizon as WPA2, so the settings screens need no changes.

**Main risks:** his patch reclaims memory from a keep-alive feature Horizon may use in sleep, and disables other firmware
functions, so sleep and local play could break. If `Connect` only receives a derived key, the passphrase has to be
fetched from the saved network profile.

**Check:** joins WPA3-only and mixed networks, rejects a wrong password cleanly, and sleep and local play still work.

### Phase 7: Full replacement (only if needed)

Consider this only if Phase 5 proves Nintendo's driver itself is the limit. Bruno's driver and `nxk` would be the base. It
must provide `wlan`, `wlan:p` and `wlan:nd` for each supported system version.

### Regression tests for Phases 4 to 6

WPA2 on 2.4 and 5 GHz, sleep and wake, Joy-Cons and Bluetooth audio during a download, local play, airplane mode, a
one-hour transfer, 20 cold boots, and a stock sysMMC boot after each session.

## 6. Tools needed

| Tool | For |
|---|---|
| devkitA64 and libnx | Probe and loader builds |
| Python 3.9 or newer | PC tools |
| Python `lz4` | Atmosphere build (Phase 0) |
| Ghidra, and hactool or hactoolnet | Taking apart `wlan` (Phase 2) |
| Arm Cortex-R4 compiler, such as devkitARM | Chip-side WPA3 code (Phase 6) |

## 7. Still unknown

- Why Horizon links at 20 MHz, what limits downloads below that, and what the two hidden settings do.
- Which country profile your console uses today.
- Whether Bruno's patch can coexist with Horizon's sleep and local play.
- Whether the firmware is still identical in 23.5.0 and 23.6.0. `wlan` isn't in those update lists, so it should be.

## 8. Sources

- Switchbrew: [WLAN services](https://switchbrew.org/wiki/WLAN_services),
  [Network Interface services](https://switchbrew.org/wiki/Network_Interface_services),
  [PCIe services](https://switchbrew.org/wiki/PCIe_services),
  [System Settings](https://switchbrew.org/wiki/System_Settings), [Boot2](https://switchbrew.org/wiki/Boot2),
  [Title list](https://switchbrew.org/wiki/Title_list), [Calibration](https://switchbrew.org/wiki/Calibration),
  [Hardware](https://switchbrew.org/wiki/Hardware)
- [ios-on-switch-lmao](https://github.com/brunostjohn/ios-on-switch-lmao) at `ba7e0fb` (`drivers/SwitchWLAN`)
- [nxk](https://github.com/MyEcoria/nxk) at `42253f8`: independent Switch Wi-Fi driver, MIT or Apache-2.0
- [Atmosphere](https://github.com/Atmosphere-NX/Atmosphere) 1.12.3 at `5a18bc2`,
  [hekate](https://github.com/CTCaer/hekate) 6.5.6 at `9bd6645`
- [emummc-overclocking](https://github.com/dominatorul/emummc-overclocking) at `cbec9ac`,
  [Horizon-OC](https://github.com/Horizon-OC/Horizon-OC) at `4504296`
- Nintendo: [EU leaflet](https://www.nintendo.com/eu/media/downloads/support_1/nintendoswitch/NSwitch_ImportantInformation_EUR.pdf),
  [supported security types](https://en-americas-support.nintendo.com/app/answers/detail/a_id/498)
- [FCC summary for the OLED](https://fccid.io/BKEHEG001),
  [ETSI EN 301 893](https://www.etsi.org/deliver/etsi_en/301800_301899/301893/02.02.01_60/en_301893v020201p.pdf)
- User reports on link rate (Low confidence; search summaries only):
  [Nintendo Life](https://www.nintendolife.com/forums/nintendo-switch-2/switch_2_game_download_speeds_via_wifi_are_slower_than_switch_1_in_spite_of_the_newer_faster_hardware),
  [GBAtemp](https://gbatemp.net/threads/howto-possibly-increase-switch-wifi-speeds.559247/)
