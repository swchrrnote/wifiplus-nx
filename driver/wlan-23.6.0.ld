/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Nintendo's wlan of HOS 23.6.0, module id bfb3ab87653eafc76098dce8e2004da7c752b285.
 * Addresses are offsets from its start. */

/* Its size in memory. Another module would start here. */
MAIN_SIZE = 0x531000;

/* Functions. */
wlan_deauthenticate    = 0x25130;
wlan_receive_eapol_2   = 0x299c4; /* second instruction, see start.S */
wlan_parse_rsn         = 0x20b00;
wlan_bss_get_ie        = 0x3f520;
wlan_supplicant_event  = 0x42be0;
wlan_handle_event      = 0x5f5a0;
wlan_associate         = 0x62d70;
wlan_set_wep_key       = 0x658d0;
wlan_set_mode_param    = 0x69b20;
wlan_iovar_get_with    = 0x6d8a0;
wlan_ioctl             = 0x6da00;
wlan_iovar_get         = 0x6df10;
wlan_iovar_set         = 0x6e2b0;
wlan_iovar_set_int     = 0x6e4c0;
wlan_wake_on_wlan      = 0xda990;
wlan_firmware_failed   = 0xfe79c; /* inside the firmware loader: makes it return an error */
wlan_channel_frequency = 0xb3230;
wlan_hosting_refused   = 0xe5cbc; /* inside the function that starts hosting: makes it return 0 */
wlan_free              = 0x106340;
wlan_memcpy            = 0x116900;

/* Space for ips.ld. docs/findings/wpa3_port.md shows why wlan doesn't need it. */
free_text       = 0x59140; /* the answer to the supplicant command "BSS", which wlan never sends */
free_text_end   = 0x5a900;
free_rodata_end = 0x166f80; /* end of the unwind table, without its end mark */
free_bss        = 0x5309c0; /* between the end of the zeroed data and the end of its page */
