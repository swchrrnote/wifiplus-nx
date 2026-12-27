// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
#pragma once
#include <switch.h>
#include <stdbool.h>

#define PROBE_VERSION "0.9.1"
#define CTRL_PORT 52420 // TCP control + UDP discovery
#define DATA_PORT 52421 // TCP and UDP test traffic
#define LINK_SIZE 512   // room for the JSON line of report_link_line

// main.c
void ui_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
extern volatile bool g_stop;
extern volatile bool g_testing; // a PC is connected: do not scan or probe now
extern const char *g_sock_desc;
void ui_flush(void);                   // main thread only

// romdump.c
void rom_dump(const char *dir, PadState *pad); // copies the chip ROM to a new file (ROM reader wlan build only)

// report.c
void report_init(void);
void report_exit(void);
void report_build(void);               // passive queries; starts a new report
bool report_rom_build(void);           // the last reports found the ROM reader wlan build
bool report_rom_first(u8 *reply);      // once: the 44 bytes of the reply that showed it
void report_scan(void);                // a normal network scan, added to the report
void report_deep(const char *path);    // talks to the wlan module directly; logs each call to path first
bool report_save(const char *path);
char *report_copy(size_t *len);        // malloc'd snapshot of the text
void report_link_line(char *out, size_t size); // one JSON object describing the current link

// dump.c
void dump_modules(const char *dir); // copies the encrypted wlan and nifm modules to the SD card

// net.c
Result net_start(void);
void net_stop(void);
