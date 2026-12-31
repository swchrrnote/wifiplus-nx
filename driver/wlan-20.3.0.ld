/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Nintendo's wlan of HOS 20.3.0, module id f5c497999bf5524e86c76576a890a3066cc79e6f.
 * Addresses are offsets from its start. */

/* Its size in memory. Another module would start here. */
MAIN_SIZE = 0x52f000;

/* Functions. */
wlan_deauthenticate    = 0x1e660;
wlan_receive_eapol_2   = 0x22eb4; /* second instruction, see start.S */
wlan_parse_rsn         = 0x2c0f0;
wlan_bss_get_ie        = 0x3c880;
wlan_supplicant_event  = 0x3fa20;
wlan_handle_event      = 0x61040;
wlan_associate         = 0x64870;
wlan_set_wep_key       = 0x67270;
wlan_set_mode_param    = 0x6b6a0;
wlan_iovar_get_with    = 0x6f440;
wlan_ioctl             = 0x6f570;
wlan_iovar_get         = 0x6fa70;
wlan_iovar_set         = 0x6fe10;
wlan_iovar_set_int     = 0x6fff0;
wlan_wake_on_wlan      = 0xdf640;
wlan_command_120       = 0xe6e40;
wlan_firmware_failed   = 0xffdc0; /* inside the firmware loader: makes it return an error */
wlan_channel_frequency = 0xb1130;
wlan_hosting_refused   = 0xefe68; /* inside the function that starts hosting: makes it return 0 */
wlan_free              = 0x107a00;
wlan_memcpy            = 0x117dc0;

/* Space for ips.ld. docs/findings/wpa3_port.md shows why wlan doesn't need it. */
free_text       = 0x5ac00; /* the answer to the supplicant command "BSS", which wlan never sends */
free_text_end   = 0x5c3a0;
free_rodata_end = 0x167340; /* end of the unwind table, without its end mark */
free_bss        = 0x52e3c0; /* between the end of the zeroed data and the end of its page */
