# Console tests

What our builds did on a real console. OLED, HOS 20.3.0, Atmosphere 1.12.3, emuMMC.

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

- The original driver on the same WPA3-only network. It should fail, which would complete the proof.
- Local play, sleep for longer than a minute, and other routers.
- The builds with channels 149-165 and with the diagnostic.
