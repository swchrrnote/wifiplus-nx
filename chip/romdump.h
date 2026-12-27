/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Only in the ROM reader builds (build/wpa3-rom.elf, build/subsdk0-rom.elf): a one-time, read-only copy of the chip's
 * ROM, for study on the PC. Shared by the chip code, the driver and the probe app. */
#ifndef NXWLAN_ROMDUMP_H
#define NXWLAN_ROMDUMP_H
#include <stdint.h>

/* A get of switch_sec_cfg with this as its argument copies `length` bytes of ROM from `address` into the answer. */
struct romdump_request {
    uint32_t magic, address, length;
};
enum {
    ROMDUMP_MAGIC = 0x3147524e /* NRG1 */,
    ROMDUMP_MIN = 4, ROMDUMP_MAX = 1024, /* bytes in one request, both word aligned */
    ROMDUMP_LIMIT = 0xB0000,             /* the chip code reads nothing at or above this */
    /* The ROM of a BCM4356 rev 3 as ios-on-switch-lmao reads it from the chip's bank registers (SwitchWLANChip.cpp).
     * The driver stops here, because reading past the end may stop the chip. */
    ROMDUMP_SIZE = 0xA0000,
};

/* What command 120 of the ROM reader build answers, 44 bytes. */
enum {
    ROMDUMP_PAGE_MAGIC = 0x3152584e /* NXR1 */,
    ROMDUMP_FAILED_MAGIC = 0x4652584e /* NXRF */, /* data holds the request's result, the offset stays */
    ROMDUMP_PAGE = 36,
    ROMDUMP_CHUNK = 28 * ROMDUMP_PAGE, /* what the driver asks the chip for at once, so no page crosses two */
};
struct romdump_page {
    uint32_t magic, offset;
    uint8_t data[ROMDUMP_PAGE]; /* the last page of the ROM is filled up with zeros */
};
_Static_assert(sizeof(struct romdump_page) == 44, "reply layout");
_Static_assert((int)ROMDUMP_CHUNK <= (int)ROMDUMP_MAX && ROMDUMP_CHUNK % 4 == 0 && ROMDUMP_SIZE % 4 == 0, "chunks");
#endif
