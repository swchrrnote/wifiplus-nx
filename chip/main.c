/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Connects Bruno St John's WPA3 code (a3/) to the firmware as one setting, "switch_sec_cfg". */
#include "a3/abi.h"
#include "a3/security.h"
#include "pmf.h"
#ifdef NXWLAN_RXLOG
#include "rxlog.h"
#endif
#ifdef NXWLAN_ROMDUMP
#include "romdump.h"
#endif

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
#ifdef NXWLAN_RXLOG
static void *wlc_of_module;
#endif

#ifdef NXWLAN_ROMDUMP
/* 1 if the argument asks for ROM, which then goes to the request. */
static int rom_request(const void *input, uint32_t input_length, struct romdump_request *request)
{
    if (!input || input_length < sizeof *request)
        return 0;
    for (size_t i = 0; i < sizeof *request; i++) /* the argument need not be aligned */
        ((uint8_t *)request)[i] = ((const uint8_t *)input)[i];
    return request->magic == ROMDUMP_MAGIC;
}

static int32_t rom_read(const struct romdump_request *request, void *output, uint32_t output_length)
{
    const uint32_t address = request->address, length = request->length;
    if ((address | length) & 3 || length < ROMDUMP_MIN || length > ROMDUMP_MAX || address > ROMDUMP_LIMIT - length)
        return -2; /* bad argument */
    if (!output || output_length < length)
        return -14; /* buffer too short */
    uint8_t *to = output;
    for (uint32_t at = 0; at < length; at += 4) {
        const uint32_t word = *(const volatile uint32_t *)(uintptr_t)(address + at);
        for (unsigned i = 0; i < 4; i++)
            to[at + i] = (uint8_t)(word >> 8 * i);
    }
    return 0;
}
#endif

/* The firmware calls this with action = 2 * id, plus 1 to set. */
static int32_t doiovar(void *ctx, const struct iovar *record, uint32_t action, const char *name, const void *input,
                       uint32_t input_length, void *output, uint32_t output_length, uint32_t scalar_size, void *iface)
{
    (void)record, (void)name, (void)input, (void)input_length, (void)scalar_size, (void)iface;
    if (ctx != &context)
        return -2;
#ifdef NXWLAN_ROMDUMP
    /* The argument is copied first: it can lie in the same buffer as the answer. */
    struct romdump_request request;
    if (action == 0 && rom_request(input, input_length, &request))
        return rom_read(&request, output, output_length);
#endif
#ifdef NXWLAN_RXLOG
    /* A request with room for more than the status also gets the record, right after it. */
    if (action == 0) {
        const int32_t result = switch_a3_sec_get(output, output_length);
        if (result == 0 && output_length >= sizeof(struct switch_a3_sec_status) + sizeof(struct rxlog_record))
            rxlog_read((struct rxlog_record *)((uint8_t *)output + sizeof(struct switch_a3_sec_status)));
        return result;
    }
    if (action == 1 && output && output_length >= sizeof(struct switch_a3_sec_cfg) &&
        ((const struct switch_a3_sec_cfg *)output)->op == SWITCH_A3_SEC_OP_CONFIGURE)
        rxlog_reset(wlc_of_module); /* a new WPA3 connection: count from zero */
#else
    if (action == 0)
        return switch_a3_sec_get(output, output_length);
#endif
    if (action == 1) {
        const int32_t result = switch_a3_sec_set(output, output_length);
        if (result == 0)
            pmf_setting(output);
        return result;
    }
    return -23; /* unsupported */
}

static uint32_t down(void *ctx)
{
    if (ctx == &context) {
        switch_a3_sec_down();
        pmf_wipe();
    }
    return 0;
}

void wpa3_initialize(void *wlc)
{
    if (!wlc) /* the firmware's own attach failed */
        return;
    switch_a3_sec_initialize(wlc);
#ifdef NXWLAN_RXLOG
    wlc_of_module = wlc;
    rxlog_reset(wlc);
#endif
    /* If this fails the setting does not exist, and the host sees that WPA3 is unavailable. */
    FIRMWARE_MODULE_REGISTER(*(void **)wlc, iovars, "nx_wpa3", &context, (void *)doiovar, 0, 0, (void *)down, 0, 0);
}
