// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
// Puts the replies of the ROM reader wlan build (driver/rom.c) in order. Plain C with no libnx, so it can be tested off
// the console. The layout is in chip/romdump.h.
#pragma once
#include "../../chip/romdump.h"
#include <stdbool.h>

#define ROM_REPLY ((unsigned)sizeof(struct romdump_page))
#define ROM_TRIES 5                                        // failed reads of one place in a row
#define ROM_WAITS (3 * ROMDUMP_SIZE / ROMDUMP_PAGE)        // replies in a row from other places: more than two rounds

typedef struct {
    uint32_t have;    // bytes collected, all in order from 0
    uint32_t waits;   // replies from other places since the last good one
    uint32_t fails;   // failed reads since the last good one
    int32_t result;   // of the last failed read
} RomReader;

typedef enum {
    ROM_NOT,     // not an answer of the ROM reader build
    ROM_DATA,    // the next bytes
    ROM_RESTART, // the copy started again from 0: throw away what was collected, then take these bytes
    ROM_WAIT,    // another place than the next one: ask again
    ROM_FAILED,  // the chip did not give the next place: ask again, at most ROM_TRIES times
    ROM_STUCK,   // give up
} RomStep;

bool rom_is_reply(const uint8_t reply[sizeof(struct romdump_page)]);
// may_restart: nothing of this copy has been kept for good yet. data and len are set for ROM_DATA and ROM_RESTART.
RomStep rom_feed(RomReader *r, const uint8_t reply[sizeof(struct romdump_page)], bool may_restart,
                 const uint8_t **data, uint32_t *len);
