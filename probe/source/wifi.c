// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// The sta_info layout comes from Bruno St John's ios-on-switch-lmao (SwitchWLANCoex.h).
// The chanspec bits are Broadcom's d11ac layout, as in Linux brcmutil/d11.c.
#include "wifi.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define REPORT_MAGIC 0x314c584eu // NXL1
#define STATUS_MAGIC 0x43455353u // chip/a3/sec_wire.h

int wifi_feed(WifiRound *r, const uint8_t reply[WIFI_REPLY]) {
    uint32_t magic;
    uint16_t failed;
    memcpy(&magic, reply, 4);
    memcpy(&failed, reply + 6, 2);
    unsigned page = reply[4];
    const uint8_t *data = reply + 8;
    unsigned pages = reply[5];
    if (magic != REPORT_MAGIC || pages < 1 + WIFI_STATION_PAGES || pages > WIFI_PAGES || page >= pages) return -1;
    if (page == 0) {
        memset(r, 0, sizeof(*r));
        memcpy(r->wifi.value, data, sizeof(r->wifi.value));
        r->wifi.failed = failed;
        r->wifi.sec_missing = 3; // until the security page arrives
        r->wifi.count_missing = (1u << WIFI_COUNTERS) - 1; // until the counters do
        r->pages = pages;
    } else if (page != r->next || pages != r->pages) {
        r->next = 0; // wait for the next round
        return 0;
    } else if (page == 2 + WIFI_STATION_PAGES) {
        memcpy(r->wifi.count, data, sizeof(r->wifi.count));
        r->wifi.count_missing = failed;
    } else if (page > WIFI_STATION_PAGES) {
        memcpy(r->wifi.sec, data, WIFI_PAGE);
        r->wifi.sec_missing = failed & 3;
    } else {
        memcpy(r->wifi.sta + (page - 1) * WIFI_PAGE, data, WIFI_PAGE);
        if (failed) r->no_sta = true;
    }
    r->next = page + 1;
    if (r->next < r->pages) return 0;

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

static bool has_count(const Wifi *w, int i) { return !(w->count_missing >> i & 1); }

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

static uint32_t sec_u32(const Wifi *w, size_t at) {
    uint32_t v;
    memcpy(&v, w->sec + at, 4);
    return v;
}

// struct switch_a3_sec_status
enum { AT_SEC_AKM = 10, AT_SEC_SAE_STATE = 11, AT_SEC_PMKSA = 12, AT_SEC_KEYED = 14, AT_SEC_H2E = 15, AT_SEC_COMMITS = 16,
       AT_SEC_CONFIRMS = 20, AT_SEC_EAPOL_RX = 24, AT_SEC_EAPOL_TX = 28, AT_SEC_MFP = 8, AKM_SAE = 8 };

static bool sec_valid(const Wifi *w) {
    if (!w || w->sec_missing & 1) return false;
    uint16_t version, size;
    memcpy(&version, w->sec + 4, 2);
    memcpy(&size, w->sec + 6, 2);
    return sec_u32(w, 0) == STATUS_MAGIC && version == 1 && size == WIFI_STATUS;
}

// The chip sets "keyed" only when the handshake is complete. Each new password clears it, and the driver has the chip
// clear it before joining any other network (chip/a3/security.c, driver/driver.c).
WifiSecurity wifi_security(const Wifi *w) {
    if (!sec_valid(w)) return WIFI_SEC_UNKNOWN;
    if (w->sec[AT_SEC_KEYED] == 0) return WIFI_SEC_NOT_WPA3;
    // Our driver sets wpa_auth to 0x80 for WPA3. Any other value belongs to another kind of connection. It doesn't
    // tell WPA2 apart: the chip reports 0x80 there too.
    if ((w->sec_missing & 2) || sec_u32(w, WIFI_STATUS) != 0x80) return WIFI_SEC_UNKNOWN;
    return w->sec[AT_SEC_KEYED] == 1 && w->sec[AT_SEC_AKM] == AKM_SAE ? WIFI_SEC_WPA3 : WIFI_SEC_UNKNOWN;
}

const char *wifi_security_name(WifiSecurity s) {
    return s == WIFI_SEC_WPA3 ? "WPA3" : s == WIFI_SEC_NOT_WPA3 ? "not WPA3" : "unknown";
}

// Broadcom's wpa_auth bits, as in Linux brcmfmac: 0x40 and 0x80 are WPA2, 0x02 and 0x04 WPA, 0 neither (open or WEP).
static const char *wpa_auth_name(uint32_t v) {
    if (!v) return "open or WEP";
    if (v & ~0xc6u) return NULL;
    return v & 0xc0 ? "WPA2" : "WPA";
}

void wifi_security_line(const Wifi *w, char *dst, size_t size) {
    switch (wifi_security(w)) {
    case WIFI_SEC_WPA3:
        snprintf(dst, size, "Security: WPA3 (confirmed by the Wi-Fi chip%s)", w->sec[AT_SEC_H2E] ? ", H2E" : "");
        break;
    case WIFI_SEC_NOT_WPA3: {
        uint32_t auth = sec_u32(w, WIFI_STATUS);
        const char *name = w->sec_missing & 2 ? NULL : wpa_auth_name(auth);
        if (name) snprintf(dst, size, "Security: not WPA3, %s (wpa_auth 0x%x)", name, (unsigned)auth);
        else snprintf(dst, size, "Security: not WPA3");
        break;
    }
    default:
        if (!w) snprintf(dst, size, "Security: unknown (needs the diagnostic wlan build and a Wi-Fi connection)");
        else if (!sec_valid(w)) snprintf(dst, size, "Security: unknown (no answer from the WPA3 code in the chip)");
        else if (w->sec_missing & 2) snprintf(dst, size, "Security: unknown (keyed %u, wpa_auth missing)", w->sec[AT_SEC_KEYED]);
        else snprintf(dst, size, "Security: unknown (keyed %u, method %u, wpa_auth 0x%x)", w->sec[AT_SEC_KEYED],
                      w->sec[AT_SEC_AKM], (unsigned)sec_u32(w, WIFI_STATUS));
    }
}

static const char *const count_names[WIFI_COUNTERS] = { "txampdu", "txmpdu", "rxampdu", "rxmpdu", "txaddbareq",
    "rxaddbaresp", "rxaddbareq", "txaddbaresp", "noba" };

#define MBPS(kbps) (unsigned)(((kbps) + 50ull) / 1000), (unsigned)(((kbps) + 50ull) % 1000 / 100)

void wifi_json(const Wifi *w, char *dst, size_t size) {
    if (!size) return;
    dst[0] = 0;
    uint32_t v;
    append(dst, size, ",\"security\":\"%s\"", wifi_security_name(wifi_security(w))); // first: never the one left out
    if (!(w->sec_missing & 2)) append(dst, size, ",\"wpa_auth\":%u", (unsigned)sec_u32(w, WIFI_STATUS));
    if (width_mhz(w)) append(dst, size, ",\"mhz\":%u", width_mhz(w));
    if (has(w, WIFI_BW_CAP)) append(dst, size, ",\"bw_cap\":%u", (unsigned)w->value[WIFI_BW_CAP]);
    if (sta_rate(w, AT_TX_RATE, &v)) append(dst, size, ",\"tx_mbps\":%u.%u", MBPS(v));
    if (sta_rate(w, AT_RX_RATE, &v)) append(dst, size, ",\"rx_mbps\":%u.%u", MBPS(v));
    if (sta_field(w, 3, AT_TX_PKTS, &v)) append(dst, size, ",\"tx_pkts\":%u", (unsigned)v);
    if (sta_field(w, 3, AT_TX_FAILED, &v)) append(dst, size, ",\"tx_failed\":%u", (unsigned)v);
    if (sta_field(w, 4, AT_RETRIED, &v)) append(dst, size, ",\"tx_retried\":%u", (unsigned)v);
    if (has(w, WIFI_PM)) append(dst, size, ",\"pm\":%u", (unsigned)w->value[WIFI_PM]);
    for (int i = WIFI_TXAMPDU; i <= WIFI_RXMPDU; i++)
        if (has_count(w, i)) append(dst, size, ",\"%s\":%u", count_names[i], (unsigned)w->count[i]);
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

// Packets per A-MPDU, counted since the chip started.
static void packed_line(const Wifi *w, WifiPrint print, const char *name, int ampdu, int mpdu) {
    uint32_t a = w->count[ampdu], m = w->count[mpdu];
    if (!has_count(w, ampdu) || !has_count(w, mpdu)) print("  %s: unknown\n", name);
    else if (!a) print("  %s: no A-MPDUs\n", name);
    else {
        unsigned tenths = (unsigned)((m * 10ull + a / 2) / a);
        print("  %s: %u.%u\n", name, tenths / 10, tenths % 10);
    }
}

void wifi_text(const Wifi *w, WifiPrint print) {
    print("wifi (from the diagnostic wlan build):\n");
    char security[WIFI_SECURITY_LINE];
    wifi_security_line(w, security, sizeof(security));
    print("  %s\n", security);
    if (sec_valid(w)) {
        print("  sae_commits_tx: %u\n  sae_confirms_tx: %u\n  eapol_rx: %u\n  eapol_tx: %u\n",
              (unsigned)sec_u32(w, AT_SEC_COMMITS), (unsigned)sec_u32(w, AT_SEC_CONFIRMS),
              (unsigned)sec_u32(w, AT_SEC_EAPOL_RX), (unsigned)sec_u32(w, AT_SEC_EAPOL_TX));
        print("  keyed: %u\n  active_akm: %u (8 SAE)\n  sae_state: %u\n  h2e_used: %u\n  mfp_attached: %u\n  pmksa_count: %u\n",
              w->sec[AT_SEC_KEYED], w->sec[AT_SEC_AKM], w->sec[AT_SEC_SAE_STATE], w->sec[AT_SEC_H2E], w->sec[AT_SEC_MFP],
              w->sec[AT_SEC_PMKSA]);
    }
    if (!(w->sec_missing & 2)) print("  wpa_auth: 0x%x\n", (unsigned)sec_u32(w, WIFI_STATUS));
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
    for (int i = 0; i < WIFI_COUNTERS; i++) line(print, count_names[i], has_count(w, i), w->count[i]);
    if (w->count_missing & WIFI_COUNT_HINT) { // the chip refused, or uses names that we don't look for
        char text[WIFI_PAGE - 3] = {0};
        memcpy(text, &w->count[1], WIFI_PAGE - 4);
        for (char *c = text; *c; c++) if (*c < ' ' || *c > '~') *c = ' ';
        print("  ampdu_dump: result %d, text \"%s\"\n", (int)w->count[0], text);
    }
    packed_line(w, print, "tx_packets_per_ampdu", WIFI_TXAMPDU, WIFI_TXMPDU);
    packed_line(w, print, "rx_packets_per_ampdu", WIFI_RXAMPDU, WIFI_RXMPDU);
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
