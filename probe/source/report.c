// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// Collects everything Horizon will tell us about its Wi-Fi without changing any setting.
#include "probe.h"
#include "rompage.h"
#include "wifi.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <malloc.h>
#include <time.h>

#define WLAN_PROGRAM_ID 0x0100000000000016ULL
#define NIFM_PROGRAM_ID 0x010000000000000FULL
#define TEXT_CAP (256 * 1024)
#define SCAN_BUF 0x10000

static Mutex s_lock;
static char *s_text;
static size_t s_len;
static char s_ssid[0x21];
static u8 s_ssid_len;
static bool s_nifm, s_set, s_setcal, s_spl;

static void out(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void out(const char *fmt, ...) {
    va_list va;
    va_start(va, fmt);
    mutexLock(&s_lock);
    if (s_len < TEXT_CAP - 1) {
        int n = vsnprintf(s_text + s_len, TEXT_CAP - s_len, fmt, va);
        if (n > 0) {
            s_len += (size_t)n;
            if (s_len > TEXT_CAP - 1) s_len = TEXT_CAP - 1;
        }
    }
    mutexUnlock(&s_lock);
    va_end(va);
}

// Hide network names: the current SSID, and any run of 4+ printable characters.
static void mask_text(u8 *d, size_t n) {
    if (s_ssid_len)
        for (size_t i = 0; i + s_ssid_len <= n; i++)
            if (!memcmp(d + i, s_ssid, s_ssid_len)) memset(d + i, 'x', s_ssid_len);
    for (size_t i = 0; i < n;) {
        size_t j = i;
        while (j < n && d[j] >= 0x20 && d[j] < 0x7F) j++;
        if (j - i >= 4) memset(d + i, 'x', j - i);
        i = j + 1;
    }
}

static void hexdump(const char *name, const u8 *src, size_t n) {
    u8 *d = malloc(n ? n : 1);
    if (!d) return;
    memcpy(d, src, n);
    mask_text(d, n);
    out("%s size=0x%zx\n", name, n);
    for (size_t i = 0; i < n; i += 32) {
        out("  %04zx ", i);
        for (size_t j = i; j < n && j < i + 32; j++) out("%02x", d[j]);
        out("\n");
    }
    free(d);
}

typedef struct {
    Result rc;
    size_t raw_size;    // bytes of plain output the server really returned (rounded up to 4)
    size_t static_size; // size of a returned pointer buffer, if any
    u8 raw[0x80];
} Probe;

// Calls a command that takes no input. If our guess about its shape is wrong, the server's
// own message parser rejects it with an error code.
static void probe(Service *s, u32 cmd, u32 attr, void *buf, size_t size, Probe *p) {
    memset(p, 0, sizeof(*p));
    if (buf) memset(buf, 0xA5, size);
    p->rc = serviceDispatchImpl(s, cmd, NULL, 0, p->raw, sizeof(p->raw), (SfDispatchParams){
        .buffer_attrs = { attr },
        .buffers = { { buf, size } },
    });
    if (R_FAILED(p->rc)) return;
    // The reply is still in TLS, so read the true sizes from it.
    HipcResponse r = hipcParseResponse(armGetTls());
    size_t overhead = 0x10 + 0x10 + (s->object_id ? 0x10 : 0); // alignment, CMIF header, domain header
    size_t bytes = (size_t)r.num_data_words * 4;
    p->raw_size = bytes > overhead ? bytes - overhead : 0;
    if (p->raw_size > sizeof(p->raw)) p->raw_size = sizeof(p->raw);
    if (r.num_statics) p->static_size = r.statics[0].size;
}

// nifm closes the whole session when it dislikes a request, so every experimental call gets a
// session of its own and the one libnx uses stays healthy.
static Result general_open(Service *g) {
    Service st;
    Result rc = smGetService(&st, "nifm:s");
    if (R_FAILED(rc)) return rc;
    const u64 reserved = 0;
    rc = serviceDispatchIn(&st, 5, reserved, .in_send_pid = true, .out_num_objects = 1, .out_objects = g);
    serviceClose(&st);
    return rc;
}

static void nifm_probe(u32 cmd, u32 attr, void *buf, size_t size, Probe *p) {
    Service g = {0};
    memset(p, 0, sizeof(*p));
    p->rc = general_open(&g);
    if (R_FAILED(p->rc)) return;
    probe(&g, cmd, attr, buf, size, p);
    serviceClose(&g);
}

// How much of a 0xA5-filled buffer was written.
static size_t extent(const u8 *b, size_t n) {
    while (n && b[n - 1] == 0xA5) n--;
    return n;
}

static void dump_probe(const char *name, const Probe *p, const u8 *buf, size_t size) {
    out("%s rc=0x%x\n", name, p->rc);
    if (R_FAILED(p->rc)) return;
    if (p->raw_size) hexdump("  raw", p->raw, p->raw_size);
    if (buf) {
        size_t used = extent(buf, size);
        if (p->static_size > used && p->static_size <= size) used = p->static_size;
        hexdump("  buffer", buf, used);
    }
}

// s == NULL means nifm, on its own session.
static void dump_channels(const char *name, Service *s, u32 cmd) {
    static const struct { u32 attr; size_t count; } shape[] = {
        { SfBufferAttr_HipcPointer | SfBufferAttr_Out, 0x26 }, // the count nifm itself uses
        { SfBufferAttr_HipcPointer | SfBufferAttr_Out, 0x40 },
        { SfBufferAttr_HipcMapAlias | SfBufferAttr_Out, 0x40 },
    };
    u16 ch[0x40];
    Probe p;
    size_t size = 0;
    for (size_t i = 0; i < sizeof(shape) / sizeof(*shape); i++) {
        size = shape[i].count * 2;
        if (s) probe(s, cmd, shape[i].attr, ch, size, &p);
        else nifm_probe(cmd, shape[i].attr, ch, size, &p);
        if (R_SUCCEEDED(p.rc)) break;
        out("%s: shape %zu rejected, rc=0x%x\n", name, i, p.rc);
    }
    out("%s rc=0x%x", name, p.rc);
    if (R_FAILED(p.rc)) { out("\n"); ui_log("%s: error 0x%x", name, p.rc); return; }
    u32 n;
    memcpy(&n, p.raw, 4);
    out(" count=%u:", n);
    char line[256] = "";
    size_t l = 0;
    for (u32 i = 0; i < n && i < size / 2; i++) {
        out(" %u", ch[i]);
        if (l < sizeof(line) - 8) l += snprintf(line + l, sizeof(line) - l, " %u", ch[i]);
    }
    out("\n");
    ui_log("%s (%u):%s", name, n, line);
}

static void setting(const char *cls, const char *key) {
    u64 size = 0, got = 0;
    u8 v[0x100] = {0};
    Result rc = setsysGetSettingsItemValueSize(cls, key, &size);
    if (R_FAILED(rc)) { out("setting %s!%s: absent (0x%x)\n", cls, key, rc); return; }
    rc = setsysGetSettingsItemValue(cls, key, v, sizeof(v) - 1, &got);
    out("setting %s!%s: rc=0x%x size=%lu hex=", cls, key, rc, size);
    for (u64 i = 0; i < got && i < 32; i++) out("%02x", v[i]);
    bool text = got > 1;
    for (u64 i = 0; i + 1 < got; i++) if (v[i] < 0x20 || v[i] > 0x7E) text = false;
    if (text) out(" text=\"%s\"", (char *)v);
    out("\n");
}

static void module_id(const char *name, u64 program) {
    u64 pid = 0;
    Result rc = pmdmntGetProcessId(&pid, program);
    if (R_FAILED(rc)) { out("module %s: pid rc=0x%x\n", name, rc); return; }
    LoaderModuleInfo m[8] = {0};
    s32 n = 0;
    rc = ldrDmntGetProcessModuleInfo(pid, m, 8, &n);
    out("module %s: rc=0x%x count=%d\n", name, rc, n);
    if (R_FAILED(rc)) return;
    for (s32 i = 0; i < n && i < 8; i++) {
        out("  build_id ");
        for (int j = 0; j < 0x20; j++) out("%02x", m[i].build_id[j]);
        out(" size=0x%lx\n", m[i].size);
    }
}

static void system_section(void) {
    char when[32];
    time_t now = time(NULL);
    strftime(when, sizeof(when), "%Y-%m-%d %H:%M:%S", localtime(&now));
    out("== system ==\nprobe_version: %s\ntime: %s\n", PROBE_VERSION, when);

    u32 v = hosversionGet();
    out("hos: %u.%u.%u\n", HOSVER_MAJOR(v), HOSVER_MINOR(v), HOSVER_MICRO(v));
    ui_log("System version %u.%u.%u", HOSVER_MAJOR(v), HOSVER_MINOR(v), HOSVER_MICRO(v));
    if (s_set) {
        SetSysFirmwareVersion fw;
        if (R_SUCCEEDED(setsysGetFirmwareVersion(&fw))) out("hos_display: %s\n", fw.display_title);
        SetSysProductModel model = 0;
        Result rc = setsysGetProductModel(&model);
        out("model: %d rc=0x%x (6 = OLED)\n", model, rc);
        if (R_SUCCEEDED(rc) && model != SetSysProductModel_Aula) ui_log("Note: this is not an OLED (model %d)", model);
    }
    if (s_spl) {
        u64 api = 0, emu = 0;
        Result rc = splGetConfig((SplConfigItem)65000, &api);
        if (R_SUCCEEDED(rc)) out("atmosphere: %lu.%lu.%lu\n", (api >> 56) & 0xFF, (api >> 48) & 0xFF, (api >> 40) & 0xFF);
        else out("atmosphere: rc=0x%x\n", rc);
        rc = splGetConfig((SplConfigItem)65007, &emu);
        out("emummc: %lu rc=0x%x (0 = sysMMC)\n", emu, rc);
        if (R_SUCCEEDED(rc)) ui_log("Running on %s", emu ? "emuMMC" : "sysMMC! Prefer emuMMC for this project");
    }
    out("applet_type: %d (0/2 = full memory, 1/3 = applet mode)\n", appletGetAppletType());
    out("operation_mode: %s\n", appletGetOperationMode() == AppletOperationMode_Console ? "docked" : "handheld");
    ClkrstSession clk;
    if (hosversionAtLeast(8, 0, 0) && R_SUCCEEDED(clkrstInitialize())) {
        u32 hz = 0;
        if (R_SUCCEEDED(clkrstOpenSession(&clk, PcvModuleId_CpuBus, 3))) {
            if (R_SUCCEEDED(clkrstGetClockRate(&clk, &hz))) out("cpu_mhz: %u\n", hz / 1000000);
            clkrstCloseSession(&clk);
        }
        clkrstExit();
    }
    out("sockets: %s\n", g_sock_desc);

    SetRegion region = 0;
    if (R_SUCCEEDED(setInitialize())) {
        Result rc = setGetRegionCode(&region);
        out("region: %d rc=0x%x (0 JPN, 1 USA, 2 EUR, 3 AUS, 4 HTK, 5 CHN)\n", region, rc);
        setExit();
    }
    if (s_setcal) {
        SetCalCountryCode cc[0x80] = {0};
        s32 n = 0;
        Result rc = setcalGetWirelessLanCountryCodes(&n, cc, 0x80);
        out("factory_country_codes rc=0x%x count=%d:", rc, n);
        if (R_SUCCEEDED(rc))
            for (s32 i = 0; i < n && i < 0x80; i++) out(" %.3s", cc[i].code);
        out("\n");
        if (R_SUCCEEDED(rc)) ui_log("Factory country codes: %d, first \"%.3s\"", n, n ? cc[0].code : "");
    }
    if (s_set) {
        static const char *keys[] = {
            "force_enable_80mhz_support", "wlan_regulatory_domain_by_user", "support_wake_on_wlan",
            "force_enable_he_support", "enable_wlan_test_api", "force_record_wpa_key",
        };
        for (size_t i = 0; i < sizeof(keys) / sizeof(*keys); i++) setting("wlan_config", keys[i]);
    }
    Result rc = pmdmntInitialize();
    if (R_SUCCEEDED(rc)) {
        rc = ldrDmntInitialize();
        if (R_SUCCEEDED(rc)) {
            module_id("wlan", WLAN_PROGRAM_ID);
            module_id("nifm", NIFM_PROGRAM_ID);
            ldrDmntExit();
        }
        pmdmntExit();
    }
    if (R_FAILED(rc)) out("module ids unavailable: 0x%x\n", rc);
}

// The ROM reader wlan build answers command 120 with ROM, a new page each call. One look is enough to know it.
static bool s_rom_build;
static u8 s_rom_first[sizeof(struct romdump_page)]; // that look's page, so that the copy need not wait for it again
static bool s_rom_kept;

bool report_rom_build(void) { return s_rom_build; }

bool report_rom_first(u8 *reply) {
    bool kept = s_rom_kept;
    if (kept) memcpy(reply, s_rom_first, sizeof(s_rom_first));
    s_rom_kept = false;
    return kept;
}

// Command 120 gives the real width and rates, but only with the diagnostic wlan build. Stock wlan
// fails it. The driver hands out one page per call, so readers take turns.
static bool wifi_read(Service *svc, Wifi *wifi) {
    static Mutex lock;
    if (hosversionGet() != MAKEHOSVERSION(20, 3, 0)) return false;
    WifiRound round = {0};
    int state = 0;
    mutexLock(&lock);
    for (int i = 0; i < 2 * WIFI_PAGES && state == 0 && !s_rom_build; i++) {
        Probe p;
        probe(svc, 120, 0, NULL, 0, &p);
        state = R_SUCCEEDED(p.rc) && p.raw_size >= WIFI_REPLY ? wifi_feed(&round, p.raw) : -1;
        if (state < 0 && R_SUCCEEDED(p.rc) && p.raw_size >= ROM_REPLY && rom_is_reply(p.raw)) {
            memcpy(s_rom_first, p.raw, sizeof(s_rom_first));
            s_rom_kept = s_rom_build = true;
        }
    }
    mutexUnlock(&lock);
    if (state != 1) return false;
    *wifi = round.wifi;
    return true;
}

// 15.0.0+: ask the driver for the channel and signal. Works on 20.3.0; the layout is only
// known for that reply size, so anything else is left alone.
static bool driver_link(u32 *channel, s32 *rssi, u8 raw[0x34], u32 *setting, Wifi *wifi, bool *have_wifi) {
    Service root = {0}, svc = {0};
    Probe p;
    bool ok = false;
    if (hosversionBefore(15, 0, 0) || R_FAILED(smGetService(&root, "wlan"))) return false;
    if (R_SUCCEEDED(serviceDispatch(&root, 0, .out_num_objects = 1, .out_objects = &svc))) {
        // Three bytes naming the radio profile in use, see docs/findings/wlan_module.md.
        probe(&svc, 31, 0, NULL, 0, &p);
        if (R_SUCCEEDED(p.rc)) *setting = p.raw[0] | p.raw[1] << 8 | p.raw[2] << 16;
        probe(&svc, 105, 0, NULL, 0, &p);
        if (R_SUCCEEDED(p.rc) && p.raw_size == 0x34) {
            u16 ch;
            memcpy(&ch, p.raw + 6, 2);
            memcpy(raw, p.raw, 0x34);
            *channel = ch;
            probe(&svc, 106, 0, NULL, 0, &p);
            if (R_SUCCEEDED(p.rc)) { memcpy(rssi, p.raw, 4); ok = true; }
        }
        *have_wifi = wifi_read(&svc, wifi);
        serviceClose(&svc);
    }
    serviceClose(&root);
    return ok;
}

// "fields" is only the part before the network name; the rest holds the SSID and router address.
static void link_line(char *dst, size_t size, Wifi *wifi, bool *have_wifi) {
    NifmInternetConnectionType type = 0;
    NifmInternetConnectionStatus st = 0;
    u32 bars = 0;
    Result rc = nifmGetInternetConnectionStatus(&type, &bars, &st);
    s32 rssi = 0;
    u32 channel = 0, setting = 0;
    u8 raw[0x34] = {0};
    bool have_rssi = driver_link(&channel, &rssi, raw, &setting, wifi, have_wifi);
    if (hosversionBefore(15, 0, 0) && R_SUCCEEDED(wlaninfInitialize())) {
        have_rssi = R_SUCCEEDED(wlaninfGetRSSI(&rssi));
        wlaninfExit();
    }
    char rs[16] = "null";
    if (have_rssi) snprintf(rs, sizeof(rs), "%d", rssi);
    char extra[320] = "";
    if (*have_wifi) wifi_json(wifi, extra, sizeof(extra));
    else snprintf(extra, sizeof(extra), ",\"security\":\"%s\"", wifi_security_name(wifi_security(NULL)));
    int n = snprintf(dst, size, "{\"rc\":%u,\"type\":\"%s\",\"bars\":%u,\"status\":%d,\"rssi\":%s,\"channel\":%u,\"setting\":\"%u/%u/%u\","
        "\"fields\":\"%02x%02x%02x%02x%02x%02x%02x%02x\",\"docked\":%s%s}",
        rc, type == NifmInternetConnectionType_WiFi ? "wifi" : type == NifmInternetConnectionType_Ethernet ? "lan" : "none",
        bars, st, rs, channel, setting & 0xFF, setting >> 8 & 0xFF, setting >> 16 & 0xFF, raw[0], raw[1], raw[2], raw[3], raw[4], raw[5], raw[6], raw[7], appletGetOperationMode() == AppletOperationMode_Console ? "true" : "false", extra);
    // A cut line would not be JSON: send less instead.
    if (n < 0 || (size_t)n >= size) snprintf(dst, size, "{\"error\":\"link line too long\"}");
}

void report_link_line(char *dst, size_t size) {
    Wifi wifi = {0};
    bool have_wifi = false;
    link_line(dst, size, &wifi, &have_wifi);
}

static void link_section(void) {
    out("\n== link ==\n");
    char line[LINK_SIZE];
    Wifi wifi = {0};
    bool have_wifi = false;
    link_line(line, sizeof(line), &wifi, &have_wifi);
    out("status: %s\n", line);
    if (have_wifi) wifi_text(&wifi, out);
    else if (s_rom_build) out("wifi: this wlan build reads the chip ROM and gives no link values\n");
    else out("wifi: width, rates and retries need the diagnostic wlan build (HOS 20.3.0, connected to a router)\n");
    ui_log("Link: %s", line);
    char security[WIFI_SECURITY_LINE];
    wifi_security_line(have_wifi ? &wifi : NULL, security, sizeof(security));
    if (!have_wifi) out("%s\n", security); // otherwise it heads the wifi block
    ui_log("\n%s\n", security);

    // The saved profile contains the Wi-Fi password: read only what we need, then wipe it.
    NifmNetworkProfileData prof = {0};
    Result rc = nifmGetCurrentNetworkProfile(&prof);
    out("profile rc=0x%x\n", rc);
    if (R_SUCCEEDED(rc)) {
        s_ssid_len = prof.wireless_setting_data.ssid_len;
        if (s_ssid_len > 0x20) s_ssid_len = 0x20;
        memcpy(s_ssid, prof.wireless_setting_data.ssid, s_ssid_len);
        out("  authentication: %u (4 WPA-PSK, 6 WPA2-PSK, 7 unknown)\n  encryption: %u (3 TKIP, 4 AES)\n  mtu: %u\n",
            prof.wireless_setting_data.unk_x24, prof.wireless_setting_data.unk_x28, prof.ip_setting_data.mtu);
    }
    explicit_bzero(&prof, sizeof(prof));

    if (hosversionAtLeast(6, 0, 0)) dump_channels("nifm allowed channels", NULL, 38);

    u8 *buf = memalign(0x1000, 0x1000);
    if (!buf) return;
    Probe p;
    nifm_probe(hosversionAtLeast(4, 0, 0) ? 36 : 13, SfBufferAttr_HipcPointer | SfBufferAttr_Out | SfBufferAttr_FixedSize, buf, 0x400, &p);
    dump_probe("nifm current access point", &p, buf, 0x400);
    nifm_probe(32, SfBufferAttr_HipcMapAlias | SfBufferAttr_Out | SfBufferAttr_FixedSize, buf, 0x1000, &p);
    dump_probe("nifm telemetry", &p, buf, 0x1000);
    explicit_bzero(buf, 0x1000);
    free(buf);
}

void report_scan(void) {
    if (!s_nifm) return;
    out("\n== scan ==\n");
    ui_log("Scanning for networks (as the settings screen does)...");
    Service g = {0}, req = {0};
    Result rc = general_open(&g);
    out("session rc=0x%x\n", rc);
    if (R_FAILED(rc)) return;
    rc = serviceDispatch(&g, 2, .out_num_objects = 1, .out_objects = &req);
    out("create rc=0x%x\n", rc);
    if (R_FAILED(rc)) { serviceClose(&g); return; }
    rc = serviceDispatch(&req, 0);
    out("submit rc=0x%x\n", rc);
    if (R_SUCCEEDED(rc)) {
        u8 busy = 1;
        int i;
        for (i = 0; i < 150 && busy && !g_stop; i++) { // up to 15 s
            svcSleepThread(100000000ULL);
            if (R_FAILED(serviceDispatchOut(&req, 1, busy))) break;
        }
        rc = serviceDispatch(&req, 2);
        out("finished=%d after=%d00ms result=0x%x\n", !busy, i, rc);
    }
    serviceClose(&req);
    serviceClose(&g);

    u8 *buf = memalign(0x1000, SCAN_BUF);
    if (!buf) return;
    const u32 cmds[2] = { 35, 47 }; // 47 is the 19.0.0+ version; its layout is undocumented
    for (int i = 0; i < 2; i++) {
        if (cmds[i] == 47 && hosversionBefore(19, 0, 0)) continue;
        Probe p;
        nifm_probe(cmds[i], SfBufferAttr_HipcMapAlias | SfBufferAttr_Out, buf, SCAN_BUF, &p);
        char name[32];
        snprintf(name, sizeof(name), "nifm scan data cmd%u", cmds[i]);
        dump_probe(name, &p, buf, SCAN_BUF);
        u32 n = 0;
        if (R_SUCCEEDED(p.rc)) { memcpy(&n, p.raw, 4); ui_log("Scan: %u networks", n); }
        else ui_log("Scan data cmd%u: error 0x%x", cmds[i], p.rc);
    }
    free(buf);
}

void report_build(void) {
    mutexLock(&s_lock);
    s_len = 0;
    s_text[0] = 0;
    mutexUnlock(&s_lock);
    system_section();
    if (!s_nifm) { out("nifm unavailable\n"); return; }
    link_section();
}

// ---- deep probe -------------------------------------------------------------------------

static const char *s_deep_path;

// Written and closed before each call, so a crash still shows which call caused it.
static void deep_mark(const char *what) {
    FILE *f = fopen(s_deep_path, "a");
    if (f) { fprintf(f, "about to call: %s\n", what); fclose(f); }
    ui_log("  %s", what);
}

void report_deep(const char *path) {
    s_deep_path = path;
    out("\n== deep ==\n");
    if (hosversionBefore(15, 0, 0)) {
        out("needs 15.0.0+\n");
        ui_log("Deep probe needs system version 15.0.0 or newer");
        return;
    }
    u8 *buf = memalign(0x1000, 0x1000);
    if (!buf) return;
    Service root = {0}, svc = {0};
    Probe p;
    deep_mark("open wlan");
    Result rc = smGetService(&root, "wlan");
    out("open wlan rc=0x%x\n", rc);
    if (R_SUCCEEDED(rc)) {
        deep_mark("wlan CreateWirelessCommunicationService");
        rc = serviceDispatch(&root, 0, .out_num_objects = 1, .out_objects = &svc);
        out("create rc=0x%x\n", rc);
        if (R_SUCCEEDED(rc)) {
            static const struct { u32 cmd; const char *name; } get[] = {
                { 30, "wlan GetState" }, { 105, "wlan GetConnectionStatus" },
                { 106, "wlan GetRssiAndSignalLevel" },
            };
            for (size_t i = 0; i < sizeof(get) / sizeof(*get); i++) {
                deep_mark(get[i].name);
                probe(&svc, get[i].cmd, 0, NULL, 0, &p);
                // On 20.3.0 the router address sits at the end of the connection status.
                if (get[i].cmd == 105 && p.raw_size >= 0x30) memset(p.raw + 0x2A, 'x', 6);
                dump_probe(get[i].name, &p, NULL, 0);
            }
            deep_mark("wlan GetAllowedChannels");
            dump_channels("wlan allowed channels", &svc, 94);
            if (hosversionAtLeast(17, 0, 0)) {
                deep_mark("wlan GetTxPower");
                probe(&svc, 202, 0, NULL, 0, &p);
                dump_probe("wlan GetTxPower", &p, NULL, 0);
            }
            deep_mark("close wlan session");
            serviceClose(&svc);
        }
        serviceClose(&root);
    }
    deep_mark("open wlan:p");
    rc = smGetService(&root, "wlan:p");
    out("open wlan:p rc=0x%x\n", rc);
    if (R_SUCCEEDED(rc)) {
        deep_mark("wlan:p CreatePrivateWirelessCommunicationService");
        rc = serviceDispatch(&root, 1, .out_num_objects = 1, .out_objects = &svc);
        out("create rc=0x%x\n", rc);
        if (R_SUCCEEDED(rc)) {
            deep_mark("wlan:p GetFwVersion");
            probe(&svc, 0, SfBufferAttr_HipcPointer | SfBufferAttr_Out, buf, 0x100, &p);
            out("wlan:p GetFwVersion rc=0x%x", p.rc);
            if (R_SUCCEEDED(p.rc)) {
                size_t n = extent(buf, 0x100);
                out(" text=\"");
                for (size_t i = 0; i < n && buf[i]; i++) out("%c", buf[i] >= 0x20 && buf[i] < 0x7F ? buf[i] : '.');
                out("\"");
            }
            out("\n");
            deep_mark("close wlan:p session");
            serviceClose(&svc);
        }
        serviceClose(&root);
    }
    free(buf);
    deep_mark("done, no crash");
}

bool report_save(const char *path) {
    size_t n;
    char *t = report_copy(&n);
    if (!t) return false;
    FILE *f = fopen(path, "w");
    bool ok = f && fwrite(t, 1, n, f) == n;
    if (f && fclose(f)) ok = false;
    free(t);
    return ok;
}

char *report_copy(size_t *len) {
    mutexLock(&s_lock);
    char *t = malloc(s_len + 1);
    if (t) { memcpy(t, s_text, s_len); t[s_len] = 0; *len = s_len; }
    mutexUnlock(&s_lock);
    return t;
}

void report_init(void) {
    mutexInit(&s_lock);
    s_text = calloc(1, TEXT_CAP);
    if (!s_text) diagAbortWithResult(MAKERESULT(Module_Libnx, LibnxError_OutOfMemory));
    s_nifm = R_SUCCEEDED(nifmInitialize(NifmServiceType_System)) || R_SUCCEEDED(nifmInitialize(NifmServiceType_User));
    s_set = R_SUCCEEDED(setsysInitialize());
    s_setcal = R_SUCCEEDED(setcalInitialize());
    s_spl = R_SUCCEEDED(splInitialize());
}

void report_exit(void) {
    if (s_spl) splExit();
    if (s_setcal) setcalExit();
    if (s_set) setsysExit();
    if (s_nifm) nifmExit();
    free(s_text);
}
