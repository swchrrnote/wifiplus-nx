// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 swchrrnote
#include "rompage.h"
#include <string.h>

bool rom_is_reply(const uint8_t reply[sizeof(struct romdump_page)]) {
    uint32_t magic;
    memcpy(&magic, reply, 4);
    return magic == ROMDUMP_PAGE_MAGIC || magic == ROMDUMP_FAILED_MAGIC;
}

RomStep rom_feed(RomReader *r, const uint8_t reply[sizeof(struct romdump_page)], bool may_restart,
                 const uint8_t **data, uint32_t *len) {
    uint32_t magic, offset;
    memcpy(&magic, reply, 4);
    memcpy(&offset, reply + 4, 4);
    if (!rom_is_reply(reply) || offset >= ROMDUMP_SIZE || offset % ROMDUMP_PAGE) return ROM_NOT;
    if (magic == ROMDUMP_FAILED_MAGIC) {
        memcpy(&r->result, reply + 8, 4);
        // The driver stays at a place it can't read. If that is not ours, it never reaches ours.
        return ++r->fails < ROM_TRIES ? ROM_FAILED : ROM_STUCK;
    }
    r->fails = 0;
    bool restart = offset == 0 && r->have != 0 && may_restart;
    if (restart) r->have = 0;
    if (offset != r->have) return ++r->waits <= ROM_WAITS ? ROM_WAIT : ROM_STUCK;
    r->waits = 0;
    *data = reply + 8;
    *len = ROMDUMP_SIZE - offset < ROMDUMP_PAGE ? ROMDUMP_SIZE - offset : ROMDUMP_PAGE;
    r->have += *len;
    return restart ? ROM_RESTART : ROM_DATA;
}
