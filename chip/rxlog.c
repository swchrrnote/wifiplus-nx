/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Only in build/wpa3-diag.elf. With PMF the firmware's management receive function (0x19a58c) drops every protected
 * frame except authentication. This records which ones arrive, and whether the hardware already decrypted them.
 * pmf.c calls it before it decrypts anything, so only what arrived is recorded, and again after it decrypted a frame.
 * It changes nothing itself. */
#include "rxlog.h"
#include "a3/clock.h"

static struct rxlog_record record;
static void *chip;

static uint16_t read16(const uint8_t *at)
{
    return (uint16_t)(at[0] | at[1] << 8);
}

static uint32_t undecrypted(void)
{
    if (!chip)
        return 0;
    const uint8_t *pub = *(const uint8_t *const *)chip;
    const uint8_t *counters = *(const uint8_t *const *)(pub + 0x88);
    return counters ? *(const volatile uint32_t *)(counters + 0x1dc) : 0;
}

void rxlog_reset(void *wlc)
{
    chip = wlc;
    for (volatile uint8_t *at = (volatile uint8_t *)&record; at < (volatile uint8_t *)(&record + 1); at++)
        *at = 0;
    record.undecrypted_at_join = undecrypted();
}

void rxlog_read(struct rxlog_record *to)
{
    record.magic = RXLOG_MAGIC;
    record.version = RXLOG_VERSION;
    record.size = sizeof record;
    record.undecrypted = undecrypted();
    const volatile uint8_t *from = (const volatile uint8_t *)&record;
    for (size_t i = 0; i < sizeof record; i++)
        ((uint8_t *)to)[i] = from[i];
}

void rxlog_note(void *wlc, void *unused, const uint8_t *status, const void *packet)
{
    (void)unused;
    const uint8_t *data = *(const uint8_t *const *)((const uint8_t *)packet + 8);
    const uint16_t length = *(const uint16_t *)((const uint8_t *)packet + 12);
    const uint16_t flags = *(const uint16_t *)((const uint8_t *)packet + 14);
    enum { PLCP = 6, HEADER = 24 };
    if (length < PLCP + 2)
        return;
    const uint8_t *frame = data + PLCP;
    const uint16_t fc = read16(frame);
    /* Management type, Protected, and not authentication. */
    if ((fc & 0x400c) != 0x4000 || (fc & 0xf0) == 0xb0)
        return;
    chip = wlc;
    const unsigned subtype = fc >> 4 & 15;
    record.total++;
    if (record.subtype[subtype] != UINT16_MAX)
        record.subtype[subtype]++;
    if (subtype != 13 || length < PLCP + HEADER || frame[4] & 1)
        return;
    if (record.actions++ >= RXLOG_SAMPLES)
        return;
    struct rxlog_sample *s = &record.sample[record.actions - 1];
    for (unsigned i = 0; i < RXLOG_STATUS; i++)
        s->status[i] = status[i];
    s->length = length;
    s->more = flags & 0x2000 ? *(const uint16_t *)((const uint8_t *)packet + 80) : 0;
    s->htc = fc >> 15;
    const unsigned body = PLCP + HEADER + 4u * s->htc;
    for (unsigned i = 0; i < RXLOG_KEPT && body + i < length; i++) {
        s->bytes[i] = data[body + i];
        s->captured++;
    }
}

void rxlog_decrypted(void *wlc, const void *packet)
{
    const uint8_t *data = *(const uint8_t *const *)((const uint8_t *)packet + 8);
    const unsigned length = *(const uint16_t *)((const uint8_t *)packet + 12);
    enum { PLCP = 6, HEADER = 24, FCS = 4 };
    const uint16_t fc = read16(data + PLCP);
    const unsigned at = PLCP + HEADER + (fc & 0x8000 ? 4u : 0); /* pmf.c keeps the HT control field or removes it */
    /* Action frames of the block ack category, and its three actions, only. */
    if ((fc & 0xf0) != 0xd0 || length < at + 2 + FCS || data[at] != 3 || data[at + 1] > 2)
        return;
    struct rxlog_ba *entry = &record.last[record.block_acks % RXLOG_BA];
    const unsigned n = length - at - FCS;
    uint64_t tsf;
    entry->time = switch_a3_clock_read(wlc, &tsf) == 0 ? (uint32_t)tsf : 0;
    entry->length = (uint8_t)(n < RXLOG_BA_BODY ? n : RXLOG_BA_BODY);
    for (unsigned i = 0; i < RXLOG_BA_BODY; i++)
        entry->body[i] = 0;
    for (unsigned i = 0; i < entry->length; i++)
        entry->body[i] = data[at + i];
    if (record.block_acks < RXLOG_BA) /* byte by byte: there is no memcpy here */
        for (unsigned i = 0; i < sizeof *entry; i++)
            ((volatile uint8_t *)&record.first[record.block_acks])[i] = ((const uint8_t *)entry)[i];
    record.block_acks++;
}

void rxlog_sent(int encrypted)
{
    if (encrypted)
        record.sent++;
    else
        record.not_sent++;
}

void rxlog_result(enum rxlog_result result)
{
    record.result[result]++;
}
