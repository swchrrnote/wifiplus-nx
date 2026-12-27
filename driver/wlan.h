/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* The functions and fields of Nintendo's wlan 20.3.0 that we use. Function addresses are in subsdk0.ld. */
#pragma once
#include <stddef.h>
#include <stdint.h>

/* Results are 0 or a negative error. ifidx is the network interface number, wl the chip's driver handle. */
int wlan_parse_rsn(const uint8_t *ie, size_t len, void *out);
const uint8_t *wlan_bss_get_ie(const void *bss, uint8_t id);
void wlan_supplicant_event(void *wpa_s, int event, const void *data);
void wlan_deauthenticate(void *wpa_s, int reason);
void wlan_receive_eapol(void *wpa_s, const uint8_t *sender, const uint8_t *frame, size_t len);
int wlan_wake_on_wlan(void *settings);
void wlan_handle_event(void *interfaces, const void *context, const uint8_t *event);
int wlan_associate(void *drv, const void *params);
int wlan_set_wep_key(void *wl, int ifidx, void *request);
int wlan_set_mode_param(void *wl, const char *ifname, int ifidx);
int wlan_iovar_set(void *wl, const char *name, int ifidx, const void *buffer, int len);
int wlan_iovar_set_int(void *wl, const char *name, int value, int ifidx);
int wlan_iovar_get(void *wl, const char *name, int ifidx, void *buffer, int len);
/* The same with an argument. The chip's answer replaces the whole buffer, which must also hold name and argument. */
int wlan_iovar_get_with(void *wl, const char *name, const void *arg, int arg_len, void *buffer, int len, int ifidx);
int wlan_ioctl(void *wl, int command, void *buffer, int len, int set, int ifidx);
int wlan_command_120(void *glue, void *message);
void *wlan_memcpy(void *to, const void *from, size_t len);

enum {
    /* parsed RSN element */
    PARSED_KEY_MGMT = 0x14,
    PARSED_CAPABILITIES = 0x18,
    PARSED_MGMT_CIPHER = 0x30,
    /* driver object, one per interface */
    DRV_IFIDX = 0x44,
    DRV_WPA_S = 0x48,
    DRV_WL = 0x170,
    /* the same object seen from the interface list, whose entries point 8 bytes into it */
    NODE_NEXT = 0,
    NODE_IFIDX = 0x3c,
    NODE_WPA_S = 0x40,
    NODE_WL = DRV_WL - 8,
    /* association parameters */
    PARAMS_BSSID = 0x00,
    PARAMS_SSID = 0x10,
    PARAMS_SSID_LEN = 0x18,
    PARAMS_MODE = 0x88,
    /* supplicant. current_ssid and current_bss are only set after associate, so the pending connection is used */
    WPA_S_REPORT = 0x2b0, /* function that takes news for the rest of wlan */
    WPA_S_STATE = 0x318,
    WPA_S_AP = 0x588, /* set while hosting */
    WPA_S_CONNECT_WORK = 0x750,
    WORK_CONNECTION = 0x30,
    CONNECTION_BSS = 0x08,
    CONNECTION_NETWORK = 0x10,
    BSS_BSSID = 0x30,
    BSS_SSID = 0x3c,
    BSS_SSID_LEN = 0x60,
    NETWORK_PASSPHRASE = 0x90,
    STATE_ASSOCIATING = 5,
    STATE_ASSOCIATED = 6,
    EVENT_PORT_AUTHORIZED = 0x38, /* the network was secured without the supplicant's help */
    /* chip event, big-endian */
    EVENT_TYPE = 0x0e,
    EVENT_STATUS = 0x12,
    EVENT_REASON = 0x16,
    EVENT_DATA_LEN = 0x1e,
    EVENT_ADDRESS = 0x22,
    EVENT_IFIDX = 0x39,
    EVENT_DATA = 0x3a,
    /* the state of the whole module, and a command on its way to the thread that owns it. Only used by diag.c */
    GLUE_STATE = 0x318,
    GLUE_SUBSTATE = 0x31c,
    MESSAGE_DATA = 0x08,
    MESSAGE_RESULT = 0x40,
    /* bus object */
    BUS_RAM_SIZE = 0x48,
    BUS_RAM_BASE = 0x21c,
    BUS_WINDOW = 0x248,
};

#define FIELD(type, object, offset) (*(type *)((uint8_t *)(object) + (offset)))
#define CONST_FIELD(type, object, offset) (*(type const *)((const uint8_t *)(object) + (offset)))
