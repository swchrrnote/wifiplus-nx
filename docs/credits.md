# Credits

This project builds on other people's work.

**Third-party files in this repository:**

| Files | From | License |
|---|---|---|
| `chip/a3/` | Bruno St John, ios-on-switch-lmao, commit `ba7e0fb`, unmodified | [BSD-2-Clause-Patent](../chip/a3/LICENSE) |
| `chip/boot.S` | Partly adapted from Bruno St John's `bootstrap.S` | [BSD-2-Clause-Patent](../chip/a3/LICENSE) |
| Hook addresses in `tools/chip_patch.py` | Bruno St John's `image.h` | Credited here and in the file |
| `loader/nx-wlan-loader.patch` | Changes to Atmosphere's loader, and contains parts of it | GPL-2.0-only, see [LICENSE](../LICENSE) |
| Message format used by `driver/`, from `chip/a3/sec_wire.h` | Bruno St John | [BSD-2-Clause-Patent](../chip/a3/LICENSE) |
| `probe/Makefile` | devkitPro libnx application template | Terms of the template |

## Research and code we rely on

| Source | Used for | License |
|---|---|---|
| [ios-on-switch-lmao](https://github.com/brunostjohn/ios-on-switch-lmao) by Bruno St John | On-chip WPA3 code, firmware function addresses, and the project that inspired this one | Repository GPL-2.0-only; the chip files we studied are BSD-2-Clause-Patent |
| [Switchbrew](https://switchbrew.org) and its contributors | Service names, command numbers, structures, settings, and the NSO and MOD0 formats | See the site |
| [Atmosphere](https://github.com/Atmosphere-NX/Atmosphere) by SciresM and contributors | Our loader is a modified version of theirs, and the layout of these docs | GPL-2.0-only |
| [hekate](https://github.com/CTCaer/hekate) by CTCaer and contributors | Boot entries | GPL-2.0-only |
| [switch-l4t-kernel-4.9](https://github.com/CTCaer/switch-l4t-kernel-4.9) and [switchroot](https://gitlab.com/switchroot) | Origin of the firmware copy in Bruno's repository, used to identify ours | See each project |
| [emuMMC](https://github.com/m4xw/emuMMC) by m4xw | How emuMMC works | GPL-2.0 |
| [Horizon-OC](https://github.com/Horizon-OC/Horizon-OC) | Using a custom loader at boot | Mixed; its loader is GPL-2.0 |
| [emummc-overclocking](https://github.com/dominatorul/emummc-overclocking) | Loading a custom module at boot | GPL-2.0 |
| [nxk](https://github.com/MyEcoria/nxk) by MyEcoria | Independent Switch Wi-Fi driver, for comparison | MIT or Apache-2.0, with some parts GPL-2.0-only |

## What we must do when we use their code

Ideas and facts, such as command numbers and how something works, are credited but carry no license duty. Copied or
modified code does.

| If we use | We must |
|---|---|
| Bruno's chip files marked `BSD-2-Clause-Patent` | Keep the SPDX line and his copyright, and ship the license text, also with compiled builds |
| Files in his repository without that mark, such as the linker scripts and build files | Treat them as GPL-2.0-only |
| Atmosphere's loader | License our modified loader under GPL-2.0-only, keep its notices, state our changes, and publish the full source of every build we release |
| Nintendo's firmware or modules | Never distribute them, patched or not. Patch on the user's own console |

These fit together: BSD-2-Clause-Patent code can be combined with GPL-2.0-only code, and the result is distributed as
GPL-2.0-only.

The rest of this project's code and documentation is licensed under **GPL-2.0-only**, see [LICENSE](../LICENSE). `probe/Makefile`
stays under the terms of the devkitPro template it is adapted from.

## Tools

| Tool | Used for |
|---|---|
| [devkitPro](https://devkitpro.org), devkitA64 and [libnx](https://github.com/switchbrew/libnx) | Building the probe. Its Makefile is based on the libnx application template |
| [Ghidra](https://github.com/NationalSecurityAgency/ghidra) | Reading Nintendo's modules |
| [Unicorn](https://www.unicorn-engine.org) | Running the chip code on the PC for testing |
| [hactool](https://github.com/SciresM/hactool) by SciresM | Unpacking modules from our own console |

## Trademarks and Nintendo's files

Nintendo Switch is a trademark of Nintendo. This project is not affiliated with or endorsed by Nintendo. No Nintendo
files, firmware or keys are included, and none may be added.
