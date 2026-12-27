# nx-wlan

Better Wi-Fi for Horizon OS on the **Switch OLED**, on **emuMMC only**: more 5 GHz channels, WPA3 and higher speed.

**State:** measuring done apart from the exact channel width; WPA3 is being researched. Nothing here changes the console's Wi-Fi yet, and the measuring app works on an OLED.

- [Take measurements](docs/measuring.md): start here
- [Documentation](docs/main.md): one page per part
- [Credits](docs/credits.md): the work this builds on, above all Bruno St John's
- [Plan](PLAN.md): phases, safety rules and open questions

| Folder | Contents |
|---|---|
| `probe/` | Measuring app for the console (`nxwlan-probe.nro`) |
| `chip/` | WPA3 code for the Wi-Fi chip, mostly by Bruno St John. Tested in an emulator only |
| `tools/` | PC-side Python tools |
| `docs/` | Documentation |
| `results/` | Your measurements, created by the first run. Private: may contain router addresses |

## License

Copyright (C) 2026 swchrrnote. Licensed under GPL-2.0-only, see [LICENSE](LICENSE), except files that say otherwise:
`chip/a3/` and `chip/boot.S` are BSD-2-Clause-Patent, copyright Bruno St John. See [credits](docs/credits.md). There is no warranty. Not affiliated
with Nintendo.
