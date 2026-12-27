# What limits the speed?

**State:** open. An OLED on HOS 20.3.0 never passed about 150 Mbit/s on 5 GHz ([measurements](measurements.md)). Everything here
comes from reading the module. The [diagnostic build](../../driver/README.md) can settle it, but has not run on a console yet.

## Most likely: a 20 MHz link

UDP upload reached 147 Mbit/s. That is 85% of the 173 Mbit/s that a 20 MHz link can carry, and it was the same with the router
set to 20 MHz. (Medium)

It isn't clear why the link would be that narrow. These parts look right:

| Step | Finding |
|---|---|
| The driver asks for 80 MHz | Yes, `bw_cap` 7 on an OLED (High) |
| The radio is off at that moment, as such a change normally requires | Yes, `0x6b6a0` switches it off first and nothing in between switches it on (High) |
| The country profile allows 80 MHz | Yes, for every profile (High) |
| The driver narrows it again later | Not found in station mode (Medium) |

The driver logs an error from the chip but carries on, so a refused setting would go unnoticed.

## If the link is 80 MHz after all

We found no fixed limit near 150 Mbit/s in `wlan`: no waiting loop, rate limiter or call to another process for each
packet. (Medium) These could still hold it back:

| Candidate | Evidence | Confidence | Test |
|---|---|---|---|
| Bluetooth shares the antenna and airtime | Station mode sets `btc_dynctl` to 3 (`0x6c030`). Its meaning is inside the chip | Low | Compare with all controllers and audio disconnected |
| Receiving is slow on one CPU core | A 90-frame queue drops new frames when full (`0xe9ef0`), and a low-priority thread empties it (`0xe986c`) | Low to Medium | Repeat at 1785 MHz |
| Too few frames under way when sending | 128 per queue | Low | Compare upload with latency |

**Not the limit:** the PCIe connection to the chip, which is more than ten times faster (High), and power saving, which stays awake
under traffic (Medium).

## Reading the diagnostic

| `bw_cap` | Width | Meaning |
|---|---|---|
| 7 | 80 MHz | The link is fine. Compare its rate with the measured speed |
| 7 | 20 MHz | Allowed, but not used: look at how the connection is made |
| 1 | 20 MHz | The chip refused the setting, or something undid it |

## For comparison

Bruno St John reports about 330 Mbit/s on the same chip with his own driver (Low, not published yet). A 20 MHz link can't carry
that, so the hardware isn't the limit.
