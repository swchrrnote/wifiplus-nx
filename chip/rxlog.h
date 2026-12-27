/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Only in the diagnostic build: a record of the protected management frames that reach the firmware's receive function.
 * Of a frame's content it keeps the first 10 bytes: the CCMP header, then category and action. If the hardware has
 * removed that header, these are the start of the content itself, too short to reach an address in full. */
#ifndef NXWLAN_RXLOG_H
#define NXWLAN_RXLOG_H
#include <stddef.h>
#include <stdint.h>

enum { RXLOG_MAGIC = 0x314c5852 /* RXL1 */, RXLOG_VERSION = 2, RXLOG_SAMPLES = 4 };
/* What pmf.c did with each frame counted in `total`. */
enum rxlog_result { RXLOG_DECRYPTED, RXLOG_BAD_MIC, RXLOG_REPLAYED, RXLOG_NOT_HANDLED, RXLOG_RESULTS };
enum { RXLOG_STATUS = 24, RXLOG_CCMP = 8, RXLOG_BODY = 6, RXLOG_KEPT = 10 };

struct rxlog_sample { /* one of the first unicast protected action frames */
    uint8_t status[RXLOG_STATUS];         /* start of the chip's receive status (d11 rxhdr) */
    uint16_t length, more;                /* packet length with PLCP and FCS; bytes not in chip memory */
    uint8_t bytes[RXLOG_CCMP + RXLOG_BODY]; /* what follows the 802.11 header; only RXLOG_KEPT are filled in */
    uint8_t captured;                     /* how many of `bytes` the frame had */
    uint8_t htc;                          /* 1 if the header had an HT control field */
};

struct rxlog_record {
    uint32_t magic;
    uint16_t version, size;
    uint32_t undecrypted;         /* the firmware's own counter, *(u32 *)(cnt + 0x1dc) */
    uint32_t undecrypted_at_join; /* the same when the WPA3 connection was configured */
    uint32_t total;               /* protected management frames other than authentication */
    uint16_t subtype[16];         /* the same by subtype */
    uint32_t actions;             /* unicast action frames among them */
    struct rxlog_sample sample[RXLOG_SAMPLES];
    uint32_t result[RXLOG_RESULTS];
};
_Static_assert(sizeof(struct rxlog_sample) == 44 && sizeof(struct rxlog_record) == 248, "record layout");

/* Called by pmf.c before it changes a frame, and then with what it did. */
void rxlog_note(void *wlc, void *unused, const uint8_t *status, const void *packet);
void rxlog_result(enum rxlog_result result);
void rxlog_reset(void *wlc);
void rxlog_read(struct rxlog_record *to);
#endif
