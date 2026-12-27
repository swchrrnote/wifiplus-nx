/*
 * Copyright (c) 2026 swchrrnote
 * SPDX-License-Identifier: GPL-2.0-only
 *
 * Atmosphere 1.12.3 expects a newer libnx than 4.12.0. This declares the missing names so that all of
 * libstratosphere compiles. They are declared only, never defined: the loader does not use them, and linking
 * would fail if it did. build.sh force-includes this file only when libnx does not have these names.
 */
#pragma once
#ifndef __ASSEMBLER__
#include <switch.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct { Service s; } FsStorageForBatchRead;

void   fsStorageForBatchReadClose(FsStorageForBatchRead *s);
Result fsStorageForBatchReadRead(FsStorageForBatchRead *s, s64 off, void *buf, u64 size);
Result fsStorageForBatchReadWrite(FsStorageForBatchRead *s, s64 off, const void *buf, u64 size);
Result fsStorageForBatchReadFlush(FsStorageForBatchRead *s);
Result fsStorageForBatchReadSetSize(FsStorageForBatchRead *s, s64 size);
Result fsStorageForBatchReadGetSize(FsStorageForBatchRead *s, s64 *out);
Result fsStorageForBatchReadOperateRange(FsStorageForBatchRead *s, FsOperationId op, s64 off, s64 size, FsRangeInfo *out);
Result fsStorageForBatchReadBatchRead(FsStorageForBatchRead *s, void *out0, void *out1, void *out2, void *out3,
                                      void *out4, void *out5, void *out6, const void *in);

typedef PglContentMetaInfo PglProgramLaunchProperty;

Result pglGetHostProgramLaunchProperty(PglProgramLaunchProperty *out, const char *content_path);
Result pglGetRunningApplicationProcessId(u64 *out);
Result pglIsRunningProcess(bool *out, u64 pid);
Result pglTriggerSnapShotDumper(PglSnapShotDumpType type, const char *arg);
Result pglEnableApplicationCrashReport2(u64 pid, bool enabled);
Result pglCreateShellEvent(PglEventObserver *out);
Result pglEventObserverGetShellEvent(PglEventObserver *observer, Event *out);
Result pglEventObserverGetShellEventInfo(PglEventObserver *observer, PmProcessEventInfo *out);

#ifdef __cplusplus
}
#endif
#endif
