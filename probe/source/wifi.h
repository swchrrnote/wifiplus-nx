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
#define WIFI_PAGES 6
#define WIFI_STATION ((WIFI_PAGES - 1) * WIFI_PAGE)

enum { WIFI_CHANSPEC, WIFI_VHTMODE, WIFI_NMODE, WIFI_BA_WSIZE, WIFI_AMPDU_MPDU, WIFI_AMSDU, WIFI_BW_CAP, WIFI_RATE, WIFI_PM,
       WIFI_VALUES };

typedef struct {
    uint32_t value[WIFI_VALUES];
    uint16_t failed;            // bit n: value[n] is missing
    uint8_t sta[WIFI_STATION];  // the chip's sta_info record, router address zeroed
    size_t sta_len;             // 0 if there is none
} Wifi;

typedef struct {
    Wifi wifi;
    unsigned next;  // page expected now
    bool no_sta;
} WifiRound;

// Takes one reply. 1: r->wifi is complete. 0: ask again. -1: this is not the diagnostic build.
int wifi_feed(WifiRound *r, const uint8_t reply[WIFI_REPLY]);

// Extra fields for the LINK reply, each starting with a comma. Only whole fields are written.
void wifi_json(const Wifi *w, char *dst, size_t size);

// The readable block of the report.
typedef void (*WifiPrint)(const char *fmt, ...);
void wifi_text(const Wifi *w, WifiPrint print);
