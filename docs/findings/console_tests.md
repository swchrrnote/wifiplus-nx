# Console tests

What our builds did on a real console. OLED, HOS 20.3.0, Atmosphere 1.12.3, emuMMC.

## 2026-12-27: channels 149-165

The build with `--channels-149`, on a console with factory code `U1`.

| Test | Result |
|---|---|
| Home network on channel 100, WPA2 | Works as before |
| Allowed channels | 37: the earlier 32 plus 149, 153, 157, 161 and 165 |
| Phone hotspot on channel 149, WPA2 | **Shown in the list, and connects.** The probe confirms channel 149 |
| Speed tests in the Switch's browser, over the hotspot | 38.8 Mbit/s (librespeed.org) and 40 (fast.com), 36 ms idle latency. A PC on the same hotspot got 250 (fast.com) |

- **The country profile was the only thing hiding these channels.** The same hotspot was invisible before. (High)
- The build ID list shows two modules in `wlan`: Nintendo's and ours.
- **The phone wasn't the limit, the Switch was.** Its browser also adds its own: with the default 64 KiB receive buffer, one
  download can carry at most about 15 Mbit/s at 36 ms. On the home network, one connection with that buffer
  [reached 37-47 Mbit/s](measurements.md), and larger buffers more than doubled it. So this says nothing about the channel
  width. (Medium: the browser's buffer size wasn't checked)
- Still open: 153-165, sleep on these channels, and the real transmit power.

**WPA3 only on the same hotspot, channel 149:** connects, at the second try.

- **H2E works.** The phone announces this newer WPA3 login, which our driver then uses. A PC next to it saw the
  announcement: WPA3 only, element 244 with value `0x20`. (High for the announcement and the connection, Medium that H2E was
  used: the chip's own report was not read)
- **The first try failed with 2110-2100.** `nifm` gives that code if a join is refused before association with a status it has
  no name for. A failed WPA3 login gives 2110-2101, and a wrong password 2110-2201, so the phone most likely refused the
  step after the login. The status itself isn't shown. Entering the password again worked. (Medium)

## 2026-12-27: WPA3 build, first run

`main` and `subsdk0` without options, loaded by our loader from its own hekate entry.

| Test | Result |
|---|---|
| Boot to the home screen | Normal |
| `status.txt` | `active`: our files were loaded |
| Router offering WPA2 and WPA3 | Connects, shown as WPA2 |
| Sleep for 1 minute | Wi-Fi works after waking up |
| Flight mode on and off | Reconnects by itself |
| **Router set to WPA3 only** | **Connects**, shown as WPA2 as designed |
| Sleep on WPA3 | Fine after waking up |
| Join by hand, name and "WPA2-PSK" typed in | Connects to the WPA3-only network |
| Wrong password on WPA3 | Error 2110-2201, which says that the password may be wrong |
| Router back to WPA2 and WPA3 | Connects again |

- **WPA3 works.** A laptop on the same router reported WPA3-Personal at the time. (High)
- **2110-2201** is the error that a wrong WPA2 password gives, so the message fits.
- The same settings also work for a network that doesn't show its name.

Still open:

- What made the phone refuse the first WPA3 try, if it happens again.
- The original driver on the same WPA3-only network. It should fail, which would complete the proof.
- Local play, sleep for longer than a minute, and other routers.
- The build with the diagnostic.
