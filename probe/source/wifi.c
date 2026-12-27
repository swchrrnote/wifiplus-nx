// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// The sta_info layout comes from Bruno St John's ios-on-switch-lmao (SwitchWLANCoex.h).
// The chanspec bits are Broadcom's d11ac layout, as in Linux brcmutil/d11.c.
#include "wifi.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define REPORT_MAGIC 0x314c584eu // NXL1

int wifi_feed(WifiRound *r, const uint8_t reply[WIFI_REPLY]) {
    uint32_t magic;
    uint16_t failed;
    memcpy(&magic, reply, 4);
    memcpy(&failed, reply + 6, 2);
    unsigned page = reply[4];
    const uint8_t *data = reply + 8;
    if (magic != REPORT_MAGIC || reply[5] != WIFI_PAGES || page >= WIFI_PAGES) return -1;
    if (page == 0) {
        memset(r, 0, sizeof(*r));
        memcpy(r->wifi.value, data, sizeof(r->wifi.value));
        r->wifi.failed = failed;
    } else if (page != r->next) {
        r->next = 0; // wait for the next round
        return 0;
    } else {
        memcpy(r->wifi.sta + (page - 1) * WIFI_PAGE, data, WIFI_PAGE);
        if (failed) r->no_sta = true;
    }
    r->next = page + 1;
    if (r->next < WIFI_PAGES) return 0;

    Wifi *w = &r->wifi;
    uint16_t len;
    memcpy(&len, w->sta + 2, 2);
    w->sta_len = r->no_sta ? 0 : len < WIFI_STATION ? len : WIFI_STATION;
    if (w->sta_len < 4) w->sta_len = 0;
    memset(w->sta + 16, 0, 6); // router address: the driver zeroes it too
    if (!w->sta_len) memset(w->sta, 0, sizeof(w->sta));
    return 1;
}

static bool has(const Wifi *w, int i) { return !(w->failed >> i & 1); }

static unsigned width_mhz(const Wifi *w) {
    if (!has(w, WIFI_CHANSPEC)) return 0;
    switch (w->value[WIFI_CHANSPEC] & 0x3800) {
    case 0x1000: return 20;
    case 0x1800: return 40;
    case 0x2000: return 80;
    default: return 0;
    }
}

// A field of sta_info, only if this version has it and the record is long enough.
static bool sta_field(const Wifi *w, unsigned version, size_t at, uint32_t *value) {
    uint16_t ver;
    memcpy(&ver, w->sta, 2);
    if (ver < version || at + 4 > w->sta_len) return false;
    memcpy(value, w->sta + at, 4);
    return true;
}

// Link rates are in kbit/s. 0 and -1 mean the chip doesn't know.
static bool sta_rate(const Wifi *w, size_t at, uint32_t *kbps) {
    return sta_field(w, 3, at, kbps) && *kbps && *kbps != UINT32_MAX;
}

enum { AT_TX_PKTS = 52, AT_TX_FAILED = 56, AT_TX_RATE = 68, AT_RX_RATE = 72, AT_RETRIED = 160, AT_EXHAUSTED = 164 };

static void append(char *dst, size_t size, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
static void append(char *dst, size_t size, const char *fmt, ...) {
    char field[64];
    va_list va;
    va_start(va, fmt);
    int n = vsnprintf(field, sizeof(field), fmt, va);
    va_end(va);
    size_t used = strlen(dst);
    if (n > 0 && (size_t)n < sizeof(field) && used + (size_t)n < size) memcpy(dst + used, field, (size_t)n + 1);
}

#define MBPS(kbps) (unsigned)(((kbps) + 50ull) / 1000), (unsigned)(((kbps) + 50ull) % 1000 / 100)

void wifi_json(const Wifi *w, char *dst, size_t size) {
    if (!size) return;
    dst[0] = 0;
    uint32_t v;
    if (width_mhz(w)) append(dst, size, ",\"mhz\":%u", width_mhz(w));
    if (has(w, WIFI_BW_CAP)) append(dst, size, ",\"bw_cap\":%u", (unsigned)w->value[WIFI_BW_CAP]);
    if (sta_rate(w, AT_TX_RATE, &v)) append(dst, size, ",\"tx_mbps\":%u.%u", MBPS(v));
    if (sta_rate(w, AT_RX_RATE, &v)) append(dst, size, ",\"rx_mbps\":%u.%u", MBPS(v));
    if (sta_field(w, 3, AT_TX_PKTS, &v)) append(dst, size, ",\"tx_pkts\":%u", (unsigned)v);
    if (sta_field(w, 3, AT_TX_FAILED, &v)) append(dst, size, ",\"tx_failed\":%u", (unsigned)v);
    if (sta_field(w, 4, AT_RETRIED, &v)) append(dst, size, ",\"tx_retried\":%u", (unsigned)v);
    if (has(w, WIFI_PM)) append(dst, size, ",\"pm\":%u", (unsigned)w->value[WIFI_PM]);
}

static void line(WifiPrint print, const char *name, bool known, uint32_t v) {
    if (known) print("  %s: %u\n", name, (unsigned)v);
    else print("  %s: unknown\n", name);
}

static void value_line(const Wifi *w, WifiPrint print, const char *name, int i) { line(print, name, has(w, i), w->value[i]); }

static void sta_line(const Wifi *w, WifiPrint print, const char *name, unsigned version, size_t at) {
    uint32_t v = 0;
    bool known = sta_field(w, version, at, &v);
    line(print, name, known, v);
}

static void rate_line(const Wifi *w, WifiPrint print, const char *name, size_t at) {
    uint32_t v;
    if (sta_rate(w, at, &v)) print("  %s: %u.%u\n", name, MBPS(v));
    else print("  %s: unknown\n", name);
}

void wifi_text(const Wifi *w, WifiPrint print) {
    print("wifi (from the diagnostic wlan build):\n");
    line(print, "width_mhz", width_mhz(w) != 0, width_mhz(w));
    if (has(w, WIFI_CHANSPEC)) {
        unsigned spec = w->value[WIFI_CHANSPEC] & 0xffff;
        print("  centre_channel: %u (%s)\n  chanspec: 0x%04x\n", spec & 0xff, (spec & 0xc000) == 0xc000 ? "5 GHz" : "2.4 GHz", spec);
    } else {
        print("  centre_channel: unknown\n");
    }
    value_line(w, print, "bw_cap_5ghz (1 20, 3 40, 7 80 MHz)", WIFI_BW_CAP);
    value_line(w, print, "vhtmode", WIFI_VHTMODE);
    value_line(w, print, "nmode", WIFI_NMODE);
    rate_line(w, print, "tx_link_mbps", AT_TX_RATE);
    rate_line(w, print, "rx_link_mbps", AT_RX_RATE);
    if (has(w, WIFI_RATE) && w->value[WIFI_RATE] != UINT32_MAX)
        print("  chip_rate_mbps: %u.%u\n", (unsigned)(w->value[WIFI_RATE] / 2), (unsigned)(w->value[WIFI_RATE] % 2 * 5));
    else
        print("  chip_rate_mbps: unknown\n");
    sta_line(w, print, "tx_packets", 3, AT_TX_PKTS);
    sta_line(w, print, "tx_failures", 3, AT_TX_FAILED);
    sta_line(w, print, "tx_retried", 4, AT_RETRIED);
    sta_line(w, print, "tx_retries_exhausted", 4, AT_EXHAUSTED);
    value_line(w, print, "power_save_mode", WIFI_PM);
    value_line(w, print, "ampdu_window", WIFI_BA_WSIZE);
    value_line(w, print, "ampdu_mpdu", WIFI_AMPDU_MPDU);
    value_line(w, print, "amsdu", WIFI_AMSDU);
    if (!w->sta_len) {
        print("  sta_info: none\n");
        return;
    }
    print("  sta_info size=0x%x\n", (unsigned)w->sta_len);
    for (size_t i = 0; i < w->sta_len; i += 32) {
        char hex[65];
        size_t n = 0;
        for (size_t j = i; j < w->sta_len && j < i + 32; j++, n += 2) snprintf(hex + n, sizeof(hex) - n, "%02x", w->sta[j]);
        print("    %04x %s\n", (unsigned)i, hex);
    }
}
