// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// The sta_info layout comes from Bruno St John's ios-on-switch-lmao (SwitchWLANCoex.h).
// The chanspec bits are Broadcom's d11ac layout, as in Linux brcmutil/d11.c.
#include "wifi.h"
#include "../../chip/rxlog.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define REPORT_MAGIC 0x314c584eu // NXL1
#define STATUS_MAGIC 0x43455353u // chip/a3/sec_wire.h
_Static_assert(sizeof(struct rxlog_record) <= WIFI_RXLOG, "the record fits its pages");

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
    } else if (page >= WIFI_RXLOG_PAGE) {
        memcpy(r->wifi.rxlog + (page - WIFI_RXLOG_PAGE) * WIFI_PAGE, data, WIFI_PAGE);
        if (failed) r->no_rxlog = true;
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
    struct rxlog_record head;
    memcpy(&head, w->rxlog, sizeof(head));
    w->have_rxlog = r->pages == WIFI_PAGES && !r->no_rxlog && head.magic == RXLOG_MAGIC && head.version == RXLOG_VERSION &&
                    head.size == sizeof(head);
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

// What the first bytes after the CCMP header, or in its place, say if they are not encrypted: a category and action of
// a kind that PMF protects. Block ack (3), SA Query (8), radio measurement (5), WNM (10). Encrypted bytes match these by
// chance less than once in a thousand.
static bool plain_action(const uint8_t *b) {
    return (b[0] == 3 && b[1] <= 2) || (b[0] == 8 && b[1] <= 1) || (b[0] == 5 && b[1] <= 5) || (b[0] == 10 && b[1] <= 27);
}

static unsigned kept_samples(const struct rxlog_record *r) {
    return r->actions < RXLOG_SAMPLES ? r->actions : RXLOG_SAMPLES;
}

enum { DECATTEMPTED = 0x8, DECERROR = 0x10, AT_RXSTATUS1 = 16 }; // d11 receive status, as in Linux brcmsmac

// 1 decrypted with the CCMP header kept, 2 decrypted with it removed, 0 not decrypted, -1 too short to tell.
static int sample_state(const struct rxlog_sample *s) {
    if (s->captured >= 4 && !(s->bytes[3] & 0x20) && plain_action(s->bytes)) return 2; // no CCMP "extended IV" bit
    if (s->captured < RXLOG_CCMP + 2) return -1;
    return plain_action(s->bytes + RXLOG_CCMP) && !(s->status[AT_RXSTATUS1] & DECERROR) ? 1 : 0;
}

void wifi_rxlog_verdict(const Wifi *w, char *dst, size_t size) {
    if (!w || !w->have_rxlog) {
        snprintf(dst, size, "protected action frames: unknown, decrypted by hardware: unknown");
        return;
    }
    struct rxlog_record r;
    memcpy(&r, w->rxlog, sizeof(r));
    unsigned yes = 0, no = 0;
    for (unsigned i = 0; i < kept_samples(&r); i++) {
        int state = sample_state(&r.sample[i]);
        if (state > 0) yes++;
        else if (state == 0) no++;
    }
    snprintf(dst, size, "protected action frames: %u, decrypted by hardware: %s", (unsigned)r.actions,
             yes && !no ? "yes" : no && !yes ? "no" : "unknown");
}

static unsigned le16(const uint8_t *at) { return at[0] | at[1] << 8; }

// One decrypted block ack frame, IEEE 802.11 9.6.5. Its number counts from 0; the time is from the first of them.
static void ba_line(WifiPrint print, unsigned number, const struct rxlog_ba *f, uint32_t start) {
    const uint8_t *b = f->body;
    char what[96];
    uint32_t after = f->time - start; // microseconds, the low half of the chip's timer
    if (f->length >= 9 && b[1] == 0)
        snprintf(what, sizeof(what), "ADDBA request, token %u, TID %u, window %u, %s, timeout %u, from %u", b[2],
                 le16(b + 3) >> 2 & 15, le16(b + 3) >> 6, le16(b + 3) & 2 ? "immediate" : "delayed", le16(b + 5),
                 le16(b + 7) >> 4);
    else if (f->length >= 9 && b[1] == 1)
        snprintf(what, sizeof(what), "ADDBA response, token %u, status %u, TID %u, window %u, timeout %u", b[2],
                 le16(b + 3), le16(b + 5) >> 2 & 15, le16(b + 5) >> 6, le16(b + 7));
    else if (f->length >= 6 && b[1] == 2)
        snprintf(what, sizeof(what), "DELBA, TID %u, sent by the %s, reason %u", le16(b + 2) >> 12,
                 le16(b + 2) & 0x800 ? "originator" : "recipient", le16(b + 4));
    else
        snprintf(what, sizeof(what), "block ack action %u, only %u bytes", b[1], f->length);
    print("    %u at %u.%03u ms: %s\n", number, (unsigned)(after / 1000), (unsigned)(after % 1000), what);
}

static void rxlog_text(const Wifi *w, WifiPrint print) {
    char verdict[WIFI_VERDICT_LINE];
    wifi_rxlog_verdict(w, verdict, sizeof(verdict));
    print("  %s\n", verdict);
    if (!w->have_rxlog) return;
    struct rxlog_record r;
    memcpy(&r, w->rxlog, sizeof(r));
    print("  undecrypted_drops: %u (%u since this WPA3 join)\n", (unsigned)r.undecrypted,
          (unsigned)(r.undecrypted - r.undecrypted_at_join));
    print("  protected_mgmt_frames: %u (not counting authentication)\n", (unsigned)r.total);
    for (unsigned i = 0; i < 16; i++)
        if (r.subtype[i]) print("    subtype %u%s: %u\n", i, i == 10 ? " (disassoc)" : i == 12 ? " (deauth)" :
                                i == 13 ? " (action)" : "", (unsigned)r.subtype[i]);
    print("  of these, decrypted by our chip code: %u\n  mic_failed: %u\n  replayed: %u\n  not_handled: %u\n",
          (unsigned)r.result[RXLOG_DECRYPTED], (unsigned)r.result[RXLOG_BAD_MIC], (unsigned)r.result[RXLOG_REPLAYED],
          (unsigned)r.result[RXLOG_NOT_HANDLED]);
    print("  our own protected frames: %u sent encrypted, %u not sent\n", (unsigned)r.sent, (unsigned)r.not_sent);
    for (unsigned i = 0; i < kept_samples(&r); i++) {
        const struct rxlog_sample *s = &r.sample[i];
        char status[2 * RXLOG_STATUS + 1] = {0}, bytes[2 * sizeof(s->bytes) + 1] = {0};
        for (unsigned j = 0; j < RXLOG_STATUS; j++) snprintf(status + 2 * j, 3, "%02x", s->status[j]);
        for (unsigned j = 0; j < s->captured && j < sizeof(s->bytes); j++) snprintf(bytes + 2 * j, 3, "%02x", s->bytes[j]);
        unsigned status1 = s->status[AT_RXSTATUS1] | s->status[AT_RXSTATUS1 + 1] << 8;
        print("    frame %u: length %u, more %u, htc %u, RxStatus1 0x%04x (decrypt tried %u, error %u)\n", i, s->length,
              s->more, s->htc, status1, !!(status1 & DECATTEMPTED), !!(status1 & DECERROR));
        print("      status %s\n      ccmp+body %s\n", status, bytes);
    }
    print("  block_ack_frames (decrypted, from the router): %u\n", (unsigned)r.block_acks);
    for (unsigned n = 0; n < r.block_acks && n < RXLOG_BA; n++) ba_line(print, n, &r.first[n], r.first[0].time);
    // Then the last ones, without those just listed.
    for (unsigned n = r.block_acks > 2 * RXLOG_BA ? r.block_acks - RXLOG_BA : RXLOG_BA; n < r.block_acks; n++)
        ba_line(print, n, &r.last[n % RXLOG_BA], r.first[0].time);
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
    rxlog_text(w, print);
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
