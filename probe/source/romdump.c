// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// Copies the Wi-Fi chip's ROM to the SD card through the ROM reader wlan build (driver/rom.c). It only reads. The copy
// holds Cypress's code: it is for study on your own PC and must not be shared.
#include "probe.h"
#include "rompage.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define BLOCK (16 * 1024) // written and flushed at once
#define IPC_TRIES 100     // calls in a row without an answer, 100 ms apart

typedef struct {
    Service *svc;
    PadState *pad;
    RomReader reader;
    Sha256Context sha;
    u32 shown; // progress printed up to here
    const char *what;
    int fd;    // -1 on the second pass, which only compares
    u32 written, used;
    u8 block[BLOCK];
} Dump;

static bool flush(Dump *d) {
    if (d->fd < 0 || !d->used) return true;
    if (write(d->fd, d->block, d->used) != (ssize_t)d->used || fsync(d->fd)) return false;
    d->written += d->used;
    d->used = 0;
    return true;
}

// One round from 0 to the end. NULL if it is complete, otherwise why it stopped.
static const char *pass(Dump *d) {
    memset(&d->reader, 0, sizeof(d->reader));
    sha256ContextCreate(&d->sha);
    d->shown = 0;
    unsigned silent = 0, calls = 0;
    while (d->reader.have < ROMDUMP_SIZE) {
        if (!(calls++ % 64)) {
            if (!appletMainLoop()) return "the app is closing";
            padUpdate(d->pad);
            if (padGetButtonsDown(d->pad) & HidNpadButton_B) return "cancelled";
            if (d->reader.waits > 64 && calls % 2048 == 1) {
                ui_log("  waiting for the copy to come round to the start");
                ui_flush();
            }
        }
        u8 reply[ROM_REPLY];
        Result rc = 0;
        if (!report_rom_first(reply)) // the report's page first, if there is one; then ask
            rc = serviceDispatchImpl(d->svc, 120, NULL, 0, reply, sizeof(reply), (SfDispatchParams){0});
        const u8 *data = NULL;
        u32 len = 0;
        RomStep step = R_SUCCEEDED(rc) ? rom_feed(&d->reader, reply, d->written == 0, &data, &len) : ROM_NOT;
        if (step == ROM_NOT) { // not connected at the moment, most likely
            if (++silent > IPC_TRIES) return "no answer (is Wi-Fi still connected?)";
            svcSleepThread(100000000ULL);
            continue;
        }
        silent = 0;
        if (step == ROM_STUCK) return "the chip did not give this part (turn airplane mode on and off to start again)";
        if (step == ROM_FAILED) svcSleepThread(100000000ULL);
        if (step == ROM_RESTART) {
            d->used = 0;
            d->shown = 0;
            sha256ContextCreate(&d->sha);
        }
        if (step != ROM_DATA && step != ROM_RESTART) continue;
        sha256ContextUpdate(&d->sha, data, len);
        for (u32 i = 0; i < len; i++) {
            if (d->fd >= 0) d->block[d->used++] = data[i];
            if (d->used == BLOCK && !flush(d)) return "could not write to the SD card";
        }
        if (d->reader.have - d->shown >= 64 * 1024 || d->reader.have == ROMDUMP_SIZE) {
            d->shown = d->reader.have;
            ui_log("  %s: %u of %u KiB", d->what, d->reader.have / 1024, ROMDUMP_SIZE / 1024);
            ui_flush();
        }
    }
    return NULL;
}

static void hex(char out[65], Sha256Context *sha) {
    u8 hash[32];
    sha256ContextGetHash(sha, hash);
    for (int i = 0; i < 32; i++) snprintf(out + 2 * i, 3, "%02x", hash[i]);
}

void rom_dump(const char *dir, PadState *pad) {
    static Dump d;
    char stamp[32], path[128], note[128];
    time_t now = time(NULL);
    strftime(stamp, sizeof(stamp), "%Y%m%d-%H%M%S", localtime(&now));
    snprintf(path, sizeof(path), "%s/chip-rom-%s.bin", dir, stamp);
    snprintf(note, sizeof(note), "%s/chip-rom-%s.txt", dir, stamp);

    Service root = {0}, svc = {0};
    Result rc = smGetService(&root, "wlan");
    if (R_SUCCEEDED(rc)) rc = serviceDispatch(&root, 0, .out_num_objects = 1, .out_objects = &svc);
    if (R_FAILED(rc)) {
        ui_log("Could not open wlan: 0x%x", rc);
        serviceClose(&root);
        return;
    }
    memset(&d, 0, sizeof(d));
    d.svc = &svc;
    d.pad = pad;
    d.fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0666); // never an existing file
    if (d.fd < 0) {
        ui_log("Could not create %s: %s", path, strerror(errno));
    } else {
        ui_log("\nReading the chip ROM. B: cancel\nTo %s", path);
        ui_flush();
        d.what = "read";
        const char *stopped = pass(&d);
        bool saved = flush(&d); // also what was collected before a stop
        saved = !close(d.fd) && saved;
        if (!saved && !stopped) stopped = "could not write to the SD card";
        char first[65] = {0}, second[65] = {0};
        hex(first, &d.sha);
        u32 reached = d.reader.have, written = d.written;
        int result = (int)d.reader.result;
        const char *again = "not done";
        d.fd = -1;
        if (!stopped) {
            ui_log("All read. Reading it a second time to compare. B: skip");
            ui_flush();
            d.what = "compare";
            if (!pass(&d)) {
                hex(second, &d.sha);
                again = strcmp(first, second) ? "DIFFERENT" : "the same";
            }
        }
        FILE *f = fopen(note, "wx");
        if (f) {
            fprintf(f, "chip ROM copy. Holds Cypress's code: keep it private.\ncomplete: %s\nbytes_read: 0x%x\n"
                       "bytes_saved: 0x%x\nsha256: %s\nsecond_read: %s\nstopped: %s\nlast_failed_result: %d\n",
                    stopped ? "no" : "yes", (unsigned)reached, (unsigned)written, first, again,
                    stopped ? stopped : "no", result);
        }
        if (!f || fclose(f)) ui_log("COULD NOT SAVE %s", note);
        if (stopped) ui_log("Stopped at 0x%x: %s. Saved 0x%x bytes.", (unsigned)reached, stopped, (unsigned)written);
        else ui_log("Done: 0x%x bytes. Second read: %s.\nsha256 %s", (unsigned)written, again, first);
    }
    serviceClose(&svc);
    serviceClose(&root);
    ui_flush();
}
