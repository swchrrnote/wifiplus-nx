# speedtest

`tools/speedtest.py` runs on the PC, drives the speed tests and saves the results. For how to use it, see
[Taking measurements](../measuring.md).

**State:** works with an OLED. UDP download figures are not reliable yet. Showing the measured width, rates and
security was tested against a mock Switch only, not on the console.

## Tests

| Test | Shows |
|---|---|
| `ping_fast`, `ping_idle` | Delay when busy, and when power saving may kick in |
| `tcp_down_1_default_buffer` | Download with Horizon's starting buffer size |
| `tcp_down_1`, `tcp_down_4` | Download with large buffers, 1 and 4 connections |
| `tcp_up_1`, `tcp_up_4` | Upload, 1 and 4 connections |
| `udp_down_100` to `udp_down_400` | How much arrives when sending at a fixed rate |
| `udp_down_100_unbatched` | The same, receiving one packet per call |
| `udp_up` | Fastest upload without TCP |

TCP averages skip the first second, while the connection is still speeding up.

## Reading the result

- With the diagnostic `wlan` build, the tool prints [WPA3 or not](probe.md#wpa3-or-not) once at the start and saves it
  as `security`.
- With the [diagnostic `wlan` build](probe.md#width-and-rates) the Switch reports its width and link rates. They are
  read right after each test, saved as the test's `link`, and shown after the figure. The notes then give the width
  and compare the best result with the link rate in that direction: above 60% of it the radio looks like the limit,
  below 40% something after the radio does, and in between it is unclear.
- Without that build, only the throughput hints at the width:
- A 2x2 802.11ac link tops out at 173.3 Mbit/s on 20 MHz and 400 Mbit/s on 40 MHz. Real data above those limits proves
  a wider channel. Staying below proves nothing.
- UDP much faster than TCP points to the network stack. The app itself could also be the limit, so compare with a wired
  run.

## Protocol 2

The PC opens every connection, so it needs no incoming firewall rule.

| Port | Use |
|---|---|
| UDP 52420 | Discovery: the PC broadcasts `NXWLAN?`, the Switch answers `NXWLAN!` |
| TCP 52420 | Control: one text command per line, one JSON reply per line |
| TCP and UDP 52421 | Test data |

| Command | Switch does |
|---|---|
| `HELLO` | Returns name, version and protocol number |
| `LINK` | Returns connection type, channel, signal and dock state. With the diagnostic build also `mhz`, `bw_cap`, `tx_mbps`, `rx_mbps`, `tx_pkts`, `tx_failed`, `tx_retried`, `pm` and `wpa_auth`, each only if known. `security` is always there: `WPA3`, `not WPA3` or `unknown` |
| `REPORT` | Returns `{"length": n}`, then `n` bytes of report text |
| `TCPDOWN streams secs buffer` | Accepts the streams and measures what it receives. Buffer 0 means default; otherwise halved until Horizon accepts it |
| `TCPUP streams secs buffer` | Accepts the streams and sends; the PC measures |
| `UDPDOWN secs batch` | Counts packets until the PC sends `SENT n` |
| `UDPUP secs` | Waits for a `HELLO` packet, then sends to that address |
| `ECHO` | Returns each packet until the PC sends `DONE` |

Test commands answer `{"ready": true}` first and send their result at the end. Failures answer `{"error": "..."}`.
Limits: 4 streams, 60 seconds. UDP packets carry 1472 bytes and start with a 4-byte big-endian number.

## Output

`results/<time>-<label>.json` holds the numbers, and `results/<time>-<label>-report.txt` holds the
[probe](probe.md) report from the same run.
