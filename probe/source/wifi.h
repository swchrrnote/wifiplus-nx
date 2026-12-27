// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// Decodes the pages of wlan command 120, which only the diagnostic wlan build answers (driver/diag.c).
// Plain C with no libnx, so it can be tested off the console.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define WIFI_REPLY 0x2c   // bytes in one reply
#define WIFI_PAGE 36      // data bytes in one reply
#define WIFI_PAGES 7      // older diagnostic builds send 6: the same without the security page
#define WIFI_STATION_PAGES 5
#define WIFI_STATION (WIFI_STATION_PAGES * WIFI_PAGE)
#define WIFI_STATUS 32    // bytes of struct switch_a3_sec_status (chip/a3/sec_wire.h), first on the security page
#define WIFI_SECURITY_LINE 96

enum { WIFI_CHANSPEC, WIFI_VHTMODE, WIFI_NMODE, WIFI_BA_WSIZE, WIFI_AMPDU_MPDU, WIFI_AMSDU, WIFI_BW_CAP, WIFI_RATE, WIFI_PM,
       WIFI_VALUES };

typedef struct {
    uint32_t value[WIFI_VALUES];
    uint16_t failed;            // bit n: value[n] is missing
    uint8_t sta[WIFI_STATION];  // the chip's sta_info record, router address zeroed
    size_t sta_len;             // 0 if there is none
    uint8_t sec[WIFI_PAGE];     // the chip's WPA3 status, then its wpa_auth setting
    uint8_t sec_missing;        // bit 0: no status, bit 1: no wpa_auth
} Wifi;

typedef enum { WIFI_SEC_UNKNOWN, WIFI_SEC_NOT_WPA3, WIFI_SEC_WPA3 } WifiSecurity;

typedef struct {
    Wifi wifi;
    unsigned next;  // page expected now
    unsigned pages; // in this round
    bool no_sta;
} WifiRound;

// Takes one reply. 1: r->wifi is complete. 0: ask again. -1: this is not the diagnostic build.
int wifi_feed(WifiRound *r, const uint8_t reply[WIFI_REPLY]);

// Was the connection secured with WPA3? w may be NULL (no diagnostic build).
WifiSecurity wifi_security(const Wifi *w);
const char *wifi_security_name(WifiSecurity s); // "WPA3", "not WPA3" or "unknown", as in the LINK reply
// The line for the screen and the report.
void wifi_security_line(const Wifi *w, char *dst, size_t size);

// Extra fields for the LINK reply, each starting with a comma. Only whole fields are written.
void wifi_json(const Wifi *w, char *dst, size_t size);

// The readable block of the report.
typedef void (*WifiPrint)(const char *fmt, ...);
void wifi_text(const Wifi *w, WifiPrint print);
