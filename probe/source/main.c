// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// NX WLAN Probe: read-only Wi-Fi measurements for the nx-wlan project.
#include "probe.h"
#include <arpa/inet.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

#define OUT_DIR "sdmc:/switch/nxwlan-probe"
#define LINES 32
#define LINE_LEN 256

volatile bool g_stop, g_testing;
const char *g_sock_desc = "none";

// Other threads queue lines; only the main thread touches the console.
static Mutex s_log_lock;
static char s_log[LINES][LINE_LEN];
static unsigned s_head, s_tail;

void ui_log(const char *fmt, ...) {
    va_list va;
    va_start(va, fmt);
    mutexLock(&s_log_lock);
    vsnprintf(s_log[s_head % LINES], LINE_LEN, fmt, va);
    s_head++;
    if (s_head - s_tail > LINES) s_tail = s_head - LINES;
    mutexUnlock(&s_log_lock);
    va_end(va);
}

void ui_flush(void) {
    mutexLock(&s_log_lock);
    for (; s_tail != s_head; s_tail++) printf("%s\n", s_log[s_tail % LINES]);
    mutexUnlock(&s_log_lock);
    consoleUpdate(NULL);
}

static bool sockets_start(void) {
    // Largest first. Applet mode may not have room for the big ones.
    static const struct { u32 max, efficiency, sessions; const char *desc; } opt[] = {
        { 4 * 1024 * 1024, 8, 8, "4 MiB max buffers, efficiency 8, 8 sessions" },
        { 1024 * 1024, 8, 8, "1 MiB max buffers, efficiency 8, 8 sessions" },
        { 256 * 1024, 4, 8, "256 KiB max buffers, efficiency 4, 8 sessions" },
        { 256 * 1024, 4, 3, "256 KiB max buffers, efficiency 4, 3 sessions" },
    };
    Result rc = 0;
    for (size_t i = 0; i < sizeof(opt) / sizeof(*opt); i++) {
        SocketInitConfig cfg = {
            .tcp_tx_buf_size = 64 * 1024, .tcp_rx_buf_size = 64 * 1024,
            .tcp_tx_buf_max_size = opt[i].max, .tcp_rx_buf_max_size = opt[i].max,
            .udp_tx_buf_size = 0x2400, .udp_rx_buf_size = 0xA500,
            .sb_efficiency = opt[i].efficiency, .num_bsd_sessions = opt[i].sessions,
            .bsd_service_type = BsdServiceType_Auto,
        };
        rc = socketInitialize(&cfg);
        if (R_SUCCEEDED(rc)) { g_sock_desc = opt[i].desc; return true; }
    }
    ui_log("Sockets failed: 0x%x. Speed tests are off.", rc);
    return false;
}

static void show_address(void) {
    static u32 shown;
    u32 ip = 0;
    if (R_FAILED(nifmGetCurrentIpAddress(&ip))) ip = 0;
    if (ip == shown) return;
    shown = ip;
    if (ip) ui_log("\nReady for the PC speed test. Switch address: %s", inet_ntoa((struct in_addr){ ip }));
    else ui_log("\nNot connected to a network.");
}

static char s_report[96], s_deep[96];

// A new pair of names per report, so repeating one never overwrites earlier results.
static void new_names(void) {
    char stamp[32];
    time_t now = time(NULL);
    strftime(stamp, sizeof(stamp), "%Y%m%d-%H%M%S", localtime(&now));
    snprintf(s_report, sizeof(s_report), OUT_DIR "/report-%s.txt", stamp);
    snprintf(s_deep, sizeof(s_deep), OUT_DIR "/deep-steps-%s.txt", stamp);
}

static void save(const char *path) {
    if (report_save(path)) ui_log("Saved %s", path);
    else ui_log("COULD NOT SAVE %s", path);
}

int main(void) {
    mutexInit(&s_log_lock);
    consoleInit(NULL);
    padConfigureInput(1, HidNpadStyleSet_NpadStandard);
    PadState pad;
    padInitializeDefault(&pad);
    appletSetMediaPlaybackState(true); // keep the screen from dimming or sleeping mid-test
    // Lets us shut sockets down cleanly if HOME > Close is used.
    appletLockExit();

    printf("NX WLAN Probe " PROBE_VERSION "  -  read-only: changes no settings\n\n");
    consoleUpdate(NULL);

    mkdir("sdmc:/switch", 0777);
    mkdir(OUT_DIR, 0777);
    new_names();

    report_init();
    bool sock = sockets_start();
    ui_flush();

    // Ask for the network like any app does; needed when started over a game.
    NifmRequest req;
    bool have_req = R_SUCCEEDED(nifmCreateRequest(&req, true));
    if (have_req) nifmRequestSubmit(&req);
    for (int i = 0; i < 100 && appletMainLoop(); i++) { // up to 10 s
        u32 ip = 0;
        if (R_SUCCEEDED(nifmGetCurrentIpAddress(&ip)) && ip) break;
        svcSleepThread(100000000ULL);
    }

    report_build(); // saved first, in case the scan misbehaves
    save(s_report);
    ui_flush();
    report_scan();
    save(s_report);
    if (sock && R_FAILED(net_start())) ui_log("Could not start the speed-test thread");
    ui_log("\nX: repeat report    Y: deep probe    -: copy modules    +: exit");
    bool rom_offered = false, rom_armed = false;

    bool armed = false;
    u64 next_ip = 0;
    while (appletMainLoop()) {
        padUpdate(&pad);
        u64 down = padGetButtonsDown(&pad);
        if (down & HidNpadButton_Plus) break;
        if (g_testing && (down & (HidNpadButton_X | HidNpadButton_Y | HidNpadButton_A | HidNpadButton_Minus | HidNpadButton_R))) {
            ui_log("Wait for the PC speed test to finish.");
            down = 0;
        }
        if (down & HidNpadButton_X) {
            new_names();
            report_build();
            report_scan();
            save(s_report);
        }
        if (down & HidNpadButton_Minus) dump_modules(OUT_DIR "/modules");
        if (!rom_offered && report_rom_build()) {
            rom_offered = true;
            ui_log("\nThis wlan build reads the Wi-Fi chip's ROM.    R: read chip ROM");
        }
        if (rom_armed && (down & HidNpadButton_A)) {
            rom_armed = false;
            rom_dump(OUT_DIR, &pad);
            continue; // the buttons of this round are used up
        } else if (rom_armed && (down & HidNpadButton_B)) {
            rom_armed = false;
            ui_log("Cancelled.");
        } else if (rom_offered && (down & HidNpadButton_R)) {
            rom_armed = true;
            armed = false;
            ui_log("\nRead the chip ROM to the SD card: stay connected to Wi-Fi and don't put the console to sleep."
                   "\nIt only reads, but a bad read could stop Wi-Fi until a reboot (hold POWER for 12 s)."
                   "\nThe file is for your own study: never share it.    A: start    B: cancel");
        }
        if (armed && (down & HidNpadButton_A)) {
            armed = false;
            report_deep(s_deep);
            save(s_report);
        } else if (down & HidNpadButton_Y) {
            armed = true;
            rom_armed = false;
            ui_log("\nDeep probe asks the Wi-Fi module directly. It only reads, but it could drop"
                   "\nWi-Fi or stop at an error screen. If so, hold POWER for 12 s and reboot."
                   "\nRun the PC speed test first. A: go ahead    B: cancel");
        } else if (armed && (down & HidNpadButton_B)) {
            armed = false;
            ui_log("Cancelled.");
        }
        if (armGetSystemTick() > next_ip) {
            show_address();
            next_ip = armGetSystemTick() + armGetSystemTickFreq();
        }
        ui_flush();
    }

    g_stop = true;
    printf("Closing...\n");
    consoleUpdate(NULL);
    net_stop();
    if (have_req) { nifmRequestCancel(&req); nifmRequestClose(&req); }
    if (sock) socketExit();
    report_exit();
    appletSetMediaPlaybackState(false);
    consoleExit(NULL);
    appletUnlockExit();
    return 0;
}
