# clm_dump

`tools/clm_dump.py` lists the regulatory profiles (channels and power limits) inside the Wi-Fi firmware.

```sh
py -3 tools/clm_dump.py path/to/firmware.bin
```

You must supply the firmware image; this project doesn't include it. The tool accepts only build 7.35.252.108
(build CRC `1be69227`, checked by SHA-256), because the table addresses are fixed for that build.

Its output is explained in [channels](../findings/channels.md).
