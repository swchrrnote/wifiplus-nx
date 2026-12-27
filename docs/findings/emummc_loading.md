# Loading on emuMMC only

**State:** design only. Nothing is built.

## Why the usual ways don't work

| Method | Problem |
|---|---|
| `/atmosphere/contents/<id>/` and `/atmosphere/exefs_patches/` | Also load on CFW sysMMC. Holding L does not bypass them for system modules |
| `/atmosphere/kips/` | fusee loads everything there, for sysMMC too |
| The emummc-overclocking method | Works only for Nintendo's storage process. `wlan` is a normal module started later |

## Design

A custom Atmosphere `loader.kip`, the technique Horizon-OC uses, with three independent locks:

1. Only the emuMMC entry in hekate references it.
2. It asks the secure monitor whether emuMMC is active before doing anything.
3. Our files sit in a private folder that stock Atmosphere never reads.

It also falls back to Nintendo's module if the `wlan` build ID is unknown or a `disable` file is on the SD card. The
probe records that build ID.

The boot entries are in [PLAN.md](../../PLAN.md), section 3.

## Decision: keep ours separate

We follow the ideas of [Horizon-OC](https://github.com/Horizon-OC/Horizon-OC) (a custom loader) and
[emummc-overclocking](https://github.com/dominatorul/emummc-overclocking) (a file used only by the emuMMC entry), but
don't merge with either for now. Our loader stays a separate file with its own hekate entry. Only one loader can run per
boot, so Horizon-OC's loader is not active when our entry is used.

## Costs

- Must be rebuilt for each Atmosphere release.
- Only one loader can run, so using it together with Horizon-OC would need a merged build later.
