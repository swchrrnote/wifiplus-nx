// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// Copies Nintendo's wlan and nifm modules from system storage to the SD card, still encrypted.
// Opens the storage only to read. Decryption happens later on the PC.
#include "probe.h"
#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>

#define CHUNK 0x100000

static Result find_program(u64 id, NcmContentId *cid) {
    NcmContentMetaDatabase db;
    NcmContentMetaKey key;
    Result rc = ncmOpenContentMetaDatabase(&db, NcmStorageId_BuiltInSystem);
    if (R_FAILED(rc)) return rc;
    rc = ncmContentMetaDatabaseGetLatestContentMetaKey(&db, &key, id);
    if (R_SUCCEEDED(rc)) rc = ncmContentMetaDatabaseGetContentIdByType(&db, cid, &key, NcmContentType_Program);
    ncmContentMetaDatabaseClose(&db);
    return rc;
}

static bool copy_program(NcmContentStorage *cs, const char *name, u64 id, const char *dir, u8 *buf) {
    NcmContentId cid;
    s64 size = 0, at = 0;
    char path[160];
    u32 v = hosversionGet();
    Result rc = find_program(id, &cid);
    if (R_SUCCEEDED(rc)) rc = ncmContentStorageGetSizeFromContentId(cs, &size, &cid);
    if (R_FAILED(rc)) { ui_log("%s: not found (0x%x)", name, rc); return false; }
    snprintf(path, sizeof(path), "%s/%s-%u.%u.%u.nca", dir, name, HOSVER_MAJOR(v), HOSVER_MINOR(v), HOSVER_MICRO(v));
    FILE *f = fopen(path, "wb");
    if (!f) { ui_log("Could not create %s", path); return false; }
    bool ok = true;
    while (ok && at < size) {
        size_t n = size - at < CHUNK ? (size_t)(size - at) : CHUNK;
        rc = ncmContentStorageReadContentIdFile(cs, buf, n, &cid, at);
        ok = R_SUCCEEDED(rc) && fwrite(buf, 1, n, f) == n;
        at += (s64)n;
    }
    if (fclose(f)) ok = false;
    if (ok) ui_log("Copied %s (%ld KB)", path, size / 1024);
    else { remove(path); ui_log("%s: copy failed (0x%x)", name, rc); }
    return ok;
}

void dump_modules(const char *dir) {
    ui_log("\nCopying the Wi-Fi modules...");
    u8 *buf = memalign(0x1000, CHUNK);
    Result rc = buf ? ncmInitialize() : MAKERESULT(Module_Libnx, LibnxError_OutOfMemory);
    if (R_FAILED(rc)) { ui_log("Could not start: 0x%x", rc); free(buf); return; }
    NcmContentStorage cs;
    rc = ncmOpenContentStorage(&cs, NcmStorageId_BuiltInSystem);
    if (R_SUCCEEDED(rc)) {
        mkdir(dir, 0777);
        bool a = copy_program(&cs, "wlan", 0x0100000000000016ULL, dir, buf);
        bool b = copy_program(&cs, "nifm", 0x010000000000000FULL, dir, buf);
        ui_log(a && b ? "Both modules copied." : "Not everything was copied, see above.");
        ncmContentStorageClose(&cs);
    } else ui_log("Could not open system storage: 0x%x", rc);
    ncmExit();
    free(buf);
}
