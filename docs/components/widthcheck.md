# widthcheck

`tools/widthcheck.py` runs on a Linux computer with a Wi-Fi card, listens to the Switch's packets and reports the channel
width they really use.

**State:** the capture works on a real card, but the first run heard too little to answer the question. The improved
version is tested with made-up packets only.

## Use

Needs Python 3.8 or newer, root, and `iw`. No other packages.

```sh
sudo python3 widthcheck.py --mac AA:BB:CC:DD:EE:FF --channel 100
```

While it listens, turn airplane mode on and off three times, letting the Switch reconnect each time. Then run the [speed test](speedtest.md) from
another computer. Results are printed and saved to `widthcheck.txt`.

## Two kinds of evidence

1. **Connection messages.** When the Switch connects, it says which widths it supports, and the router says which it will
   use. These are sent slowly, so almost any card can hear them.
2. **Data packets.** The card reports the width and rate of each packet it hears. This is the direct answer, but needs a
   card that can decode fast packets, placed close to the Switch.

| Field | Meaning |
|---|---|
| `n_40mhz_supported` | The sender supports 40 MHz |
| `ac_supported` | The sender supports 802.11ac |
| `asks_for_max_mhz` | The sender asks the other side to stay at or below this width |
| `n_40mhz_in_use`, `ac_80mhz_in_use` | What the router runs |

"Switch scan says" comes from the requests the Switch sends while looking for networks. "Other devices" shows whether the
card can decode fast packets at all.

Damaged packets are used too, if the Switch's full address is intact, because their radio details are still valid.

## Limits

- The card stops being a normal network connection while the script runs, and is put back at the end.
- Not every card or driver supports this mode, or 80 MHz in it. The script falls back to 40 and then 20 MHz, and says so.
  At a narrower setting it misses wider data packets, so only the connection messages can be trusted.
- A card may miss fast packets that use more streams than it has. Moving the Switch away from the router, with the Linux
  computer beside it, makes the Switch use slower packets that are easier to hear.
- "Not enough packets" usually means a wrong MAC address or channel, or a card too far from the Switch.

## Privacy

It never transmits, stores no packets, and leaves addresses and network names out of its output. Only use it on your own
network.
