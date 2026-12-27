/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Only in build/subsdk0-rom.elf, in place of diag.c: a one-time copy of the Wi-Fi chip's ROM for study on the PC.
 *
 * Command 120 answers with one page of ROM per call (chip/romdump.h), in ascending order, and starts again after the
 * last one. The command takes no input, so the caller can't pick a place: it takes the offset from the reply. It only
 * reads from the chip, only when asked, and only while connected to a router. */
#include "../chip/a3/sec_wire.h"
#include "../chip/romdump.h"
#include "wlan.h"

enum { STATE_STATION = 3, SUBSTATE_CONNECTED = 2, NOT_ANSWERED = -1000 };

/* All of this is used only by the thread that handles commands and opens modes. */
static void *chip;
static int chip_ifidx;
static uint32_t offset;        /* of the next page */
static uint32_t held = ~0u;    /* the offset of the chunk in `chunk` */
static uint8_t chunk[ROMDUMP_CHUNK];

int hook_set_mode(void *wl, const char *ifname, int ifidx);

/* Replaces hook_set_mode, and remembers which chip it was for. The copy starts again from 0. */
int hook_set_mode_diag(void *wl, const char *ifname, int ifidx)
{
    chip = wl;
    chip_ifidx = ifidx;
    offset = 0;
    held = ~0u;
    return hook_set_mode(wl, ifname, ifidx);
}

static int read_chunk(uint32_t base)
{
    const uint32_t left = ROMDUMP_SIZE - base;
    const uint32_t length = left < ROMDUMP_CHUNK ? left : ROMDUMP_CHUNK;
    const struct romdump_request request = {ROMDUMP_MAGIC, base, length};
    held = ~0u;
    const int result = wlan_iovar_get_with(chip, SWITCH_A3_SEC_IOVAR, &request, sizeof request, chunk, (int)length,
                                           chip_ifidx);
    if (result != 0)
        return result;
    /* The chip's answer replaces the request. If the name is still there, it did not. ROM does not start with it. */
    static const char name[] = SWITCH_A3_SEC_IOVAR;
    size_t same = 0;
    while (same < sizeof name && chunk[same] == (uint8_t)name[same])
        same++;
    if (same == sizeof name)
        return NOT_ANSWERED;
    held = base;
    return 0;
}

/* Replaces the empty handler of command 120. */
int hook_link_report(void *glue, void *message)
{
    const int result = wlan_command_120(glue, message);
    struct romdump_page *reply = FIELD(struct romdump_page *, message, MESSAGE_DATA);
    if (!chip || !reply || FIELD(int, glue, GLUE_STATE) != STATE_STATION ||
        FIELD(int, glue, GLUE_SUBSTATE) != SUBSTATE_CONNECTED)
        return result;
    const uint32_t base = offset - offset % ROMDUMP_CHUNK;
    const int failed = held == base ? 0 : read_chunk(base);
    reply->offset = offset;
    for (unsigned i = 0; i < ROMDUMP_PAGE; i++)
        reply->data[i] = 0;
    if (failed != 0) { /* stay here: the next call tries again */
        reply->magic = ROMDUMP_FAILED_MAGIC;
        for (unsigned i = 0; i < 4; i++)
            reply->data[i] = (uint8_t)((uint32_t)failed >> 8 * i);
    } else {
        reply->magic = ROMDUMP_PAGE_MAGIC;
        for (unsigned i = 0; i < ROMDUMP_PAGE && offset + i < ROMDUMP_SIZE; i++)
            reply->data[i] = chunk[offset - base + i];
        offset = offset + ROMDUMP_PAGE < ROMDUMP_SIZE ? offset + ROMDUMP_PAGE : 0;
    }
    FIELD(int, message, MESSAGE_RESULT) = 0;
    return result;
}
