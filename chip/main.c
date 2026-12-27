/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Connects Bruno St John's WPA3 code (a3/) to the firmware as one setting, "switch_sec_cfg". */
#include "a3/abi.h"
#include "a3/security.h"

struct iovar {
    const char *name;
    uint16_t id, flags, type, min_length;
};
_Static_assert(sizeof(struct iovar) == 12, "firmware iovar record");

enum { IOVAR_BUFFER = 8 };

static const struct iovar iovars[] = {
    {SWITCH_A3_SEC_IOVAR, 0, 0, IOVAR_BUFFER, sizeof(struct switch_a3_sec_status)},
    {0},
};

typedef int32_t (*register_fn)(void *pub, const struct iovar *, const char *name, void *ctx, void *doiovar,
                               void *watchdog, void *up, void *down, const struct iovar *, void *);
#define FIRMWARE_MODULE_REGISTER ((register_fn)0x27675)

static uint8_t context;

/* The firmware calls this with action = 2 * id, plus 1 to set. */
static int32_t doiovar(void *ctx, const struct iovar *record, uint32_t action, const char *name, const void *input,
                       uint32_t input_length, void *output, uint32_t output_length, uint32_t scalar_size, void *iface)
{
    (void)record, (void)name, (void)input, (void)input_length, (void)scalar_size, (void)iface;
    if (ctx != &context)
        return -2;
    if (action == 0)
        return switch_a3_sec_get(output, output_length);
    if (action == 1)
        return switch_a3_sec_set(output, output_length);
    return -23; /* unsupported */
}

static uint32_t down(void *ctx)
{
    if (ctx == &context)
        switch_a3_sec_down();
    return 0;
}

void wpa3_initialize(void *wlc)
{
    if (!wlc) /* the firmware's own attach failed */
        return;
    switch_a3_sec_initialize(wlc);
    /* If this fails the setting does not exist, and the host sees that WPA3 is unavailable. */
    FIRMWARE_MODULE_REGISTER(*(void **)wlc, iovars, "nx_wpa3", &context, (void *)doiovar, 0, 0, (void *)down, 0, 0);
}
