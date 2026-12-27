# Building

## Probe

Needs devkitPro with devkitA64 and libnx. Built with GCC 16.1 and libnx 4.12.0.

In the devkitPro MSYS2 shell:

```sh
cd probe
make
```

This produces `probe/nxwlan-probe.nro`. `make clean` removes the build output.

If it says `Please set DEVKITPRO`, run `export DEVKITPRO=/opt/devkitpro` first. In that shell the Windows-style path
`/c/devkitPro` was not accepted.

## WPA3 chip code

See [wpa3_chip](components/wpa3_chip.md#building).

## WPA3 driver module

See [the driver module](../driver/README.md#build). Build the chip code first.

## Loader

See [the loader](../loader/README.md#build).

## PC tools

Nothing to build. They need Python 3.9 or newer and no extra packages. On Windows, run them with
`py -3`, because plain `python` can start an old Python 2.7.
