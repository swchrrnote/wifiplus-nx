# WPA3 emulator test

`chip/test/emulate.py` runs the real [WPA3 chip code](wpa3_chip.md) in an Arm emulator on the PC, against a simulated
router.

**State:** all 13 tests pass. This is not a test on real hardware.

## How it works

- The code runs from a patched copy of the firmware, as it would on the chip.
- The chip's own functions, such as packets, timers and the crypto in its ROM, are replaced by simple versions in Python.
- `chip/test/router.py` plays the router. It was written from the Wi-Fi standard, **not** from the code under test, so
  both sides are unlikely to share a mistake.

Before each run, the router checks itself against published values: AES (FIPS 197), key wrap (RFC 3394), CMAC (RFC 4493),
map to curve (RFC 9380), and the password, WPA3 commit and H2E examples from IEEE 802.11 Annex J.

## Running it

```powershell
py -3.12 -m pip install unicorn
```
```powershell
py -3.12 chip/test/emulate.py firmware.bin chip/build/wpa3.elf
```

You supply the firmware image. It takes about 10 seconds.

## Results, 2026-12-27

| Test | Result |
|---|---|
| Start-up, and both failure cases | Pass |
| **Off or cleared: all calls go to Nintendo's code** | Pass |
| Bad settings are refused | Pass |
| WPA3 connect, reconnect and key change, older method | Pass |
| The same with the newer method (H2E) | Pass |
| Replies split between chip and console memory | Pass |
| Busy router asks for a token, both methods | Pass |
| Wrong password, both methods: refused, no keys installed | Pass |
| Router never answers: gives up after 4 seconds | Pass |
| Broken, foreign and echoed replies | Pass |
| Key exchange on the chip for WPA2 (not planned for use) | Pass |

"Connect" means the router accepted the handshake, and every key on both sides matched: pairwise, group and management.

The deepest stack use was 1,328 bytes, not counting the chip's own functions.

**Does the test catch faults?** Nine deliberate breaks in the built code were all caught. One first attempt was not, because
it changed a letter the code overwrites anyway; changing another part of the same text was caught.

## What this doesn't show

- That the addresses of the chip's own functions are right, or that they behave like our versions.
- Timing on the real chip, radio behaviour, or enough free memory in daily use.
- Sleep and local play. The "off" test only shows that our hooks step aside.
- Anything on the console side.

## Credit

The code under test is by **Bruno St John**, see [credits](../credits.md). The emulator is
[Unicorn](https://www.unicorn-engine.org).
