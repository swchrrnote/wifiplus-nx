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
#define WIFI_PAGES 19     // older diagnostic builds send 6, 7, 8 or 15: the same with a shorter end, or none
#define WIFI_STATION_PAGES 5
#define WIFI_STATION (WIFI_STATION_PAGES * WIFI_PAGE)
#define WIFI_STATUS 32    // bytes of struct switch_a3_sec_status (chip/a3/sec_wire.h), first on the security page
#define WIFI_SECURITY_LINE 96
#define WIFI_RXLOG_PAGE (3 + WIFI_STATION_PAGES)                  // the first page of the record of chip/rxlog.h
#define WIFI_RXLOG ((WIFI_PAGES - WIFI_RXLOG_PAGE) * WIFI_PAGE)   // room for it
#define WIFI_VERDICT_LINE 96

enum { WIFI_CHANSPEC, WIFI_VHTMODE, WIFI_NMODE, WIFI_BA_WSIZE, WIFI_AMPDU_MPDU, WIFI_AMSDU, WIFI_BW_CAP, WIFI_RATE, WIFI_PM,
       WIFI_VALUES };
// The chip's A-MPDU counters, on the last page. An A-MPDU is one transmission carrying several packets (MPDUs).
enum { WIFI_TXAMPDU, WIFI_TXMPDU, WIFI_RXAMPDU, WIFI_RXMPDU, WIFI_TXADDBAREQ, WIFI_RXADDBARESP, WIFI_RXADDBAREQ,
       WIFI_TXADDBARESP, WIFI_NOBA, WIFI_COUNTERS };

typedef struct {
    uint32_t value[WIFI_VALUES];
    uint16_t failed;            // bit n: value[n] is missing
    uint8_t sta[WIFI_STATION];  // the chip's sta_info record, router address zeroed
    size_t sta_len;             // 0 if there is none
    uint8_t sec[WIFI_PAGE];     // the chip's WPA3 status, then its wpa_auth setting
    uint8_t sec_missing;        // bit 0: no status, bit 1: no wpa_auth
    uint32_t count[WIFI_COUNTERS];
    uint16_t count_missing;     // bit n: count[n] is missing. WIFI_COUNT_HINT: see wifi_text
    uint8_t rxlog[WIFI_RXLOG];  // struct rxlog_record: protected management frames the chip received
    bool have_rxlog;
} Wifi;

#define WIFI_COUNT_HINT 0x8000 // count holds the chip's result and the start of its text instead

typedef enum { WIFI_SEC_UNKNOWN, WIFI_SEC_NOT_WPA3, WIFI_SEC_WPA3 } WifiSecurity;

typedef struct {
    Wifi wifi;
    unsigned next;  // page expected now
    unsigned pages; // in this round
    bool no_sta, no_rxlog;
} WifiRound;

// Takes one reply. 1: r->wifi is complete. 0: ask again. -1: this is not the diagnostic build.
int wifi_feed(WifiRound *r, const uint8_t reply[WIFI_REPLY]);

// Was the connection secured with WPA3? w may be NULL (no diagnostic build).
WifiSecurity wifi_security(const Wifi *w);
const char *wifi_security_name(WifiSecurity s); // "WPA3", "not WPA3" or "unknown", as in the LINK reply
// The line for the screen and the report.
void wifi_security_line(const Wifi *w, char *dst, size_t size);

// "protected action frames: N, decrypted by hardware: yes/no/unknown"
void wifi_rxlog_verdict(const Wifi *w, char *dst, size_t size);

// Extra fields for the LINK reply, each starting with a comma. Only whole fields are written.
void wifi_json(const Wifi *w, char *dst, size_t size);

// The readable block of the report.
typedef void (*WifiPrint)(const char *fmt, ...);
void wifi_text(const Wifi *w, WifiPrint print);
