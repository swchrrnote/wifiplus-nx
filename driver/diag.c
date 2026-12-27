/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Only in build/subsdk0-diag.elf. Lets the probe app read what the Wi-Fi link really runs at: width, rate, retries,
 * whether the chip secured it with WPA3, how many packets it puts in one A-MPDU, and which protected management frames
 * arrived (chip/rxlog.c).
 *
 * wlan's command 120 has a reply buffer but no code behind it, so it always fails. Here it answers with one page of
 * values per call. It only reads from the chip, only when asked, and only while connected to a router. */
#include "../chip/a3/sec_wire.h"
#include "../chip/rxlog.h"
#include "wlan.h"

enum { STATE_STATION = 3, SUBSTATE_CONNECTED = 2, REPORT_MAGIC = 0x314c584e /* NXL1 */, PAGE_SIZE = 36 };
enum { CMD_GET_RATE = 12, CMD_GET_BSSID = 23, CMD_GET_PM = 85, BAND_5G = 1, STATION_ADDRESS = 16 };
/* What a request's buffer holds. Only the text of "dump" needs the large one; wlan itself takes up to 8 KiB. */
enum { ANSWER_SIZE = 512, DUMP_SIZE = 1500 };

struct page { /* the reply to one call, 0x2c bytes */
    uint32_t magic;
    uint8_t page, pages;
    uint16_t failed; /* page 0: one bit per value. Other pages: 1 if there is no data */
    uint8_t data[PAGE_SIZE];
};
enum { STATION_PAGES = 5, SECURITY_PAGE = 1 + STATION_PAGES, AMPDU_PAGE, RXLOG_PAGE };
enum { RXLOG_PAGES = (sizeof(struct rxlog_record) + PAGE_SIZE - 1) / PAGE_SIZE, PAGES = RXLOG_PAGE + RXLOG_PAGES };
enum { NO_STATUS = 1, NO_WPA_AUTH = 2 }; /* what the security page can lack */
enum { STATUS_SIZE = sizeof(struct switch_a3_sec_status) };
_Static_assert(STATUS_SIZE + 4 == PAGE_SIZE, "the security page holds the status and wpa_auth");

/* All of this is used only by the thread that handles commands and opens modes. */
static void *chip;
static int chip_ifidx, next_page, station_result;
static uint8_t answer[DUMP_SIZE + 4]; /* the chip writes here, and the last bytes stay zero */
static uint8_t station[STATION_PAGES * PAGE_SIZE];
static uint8_t security[PAGE_SIZE];
static int security_failed;
static uint8_t rxlog[RXLOG_PAGES * PAGE_SIZE];
static int rxlog_failed;
_Static_assert(STATUS_SIZE + sizeof(struct rxlog_record) <= ANSWER_SIZE, "status and record fit in one answer");

/* Counters in the text of the chip's "dump ampdu", in the order they are sent. */
static const char counter_names[][12] = {"txampdu",     "txmpdu",     "rxampdu",     "rxmpdu", "txaddbareq",
                                         "rxaddbaresp", "rxaddbareq", "txaddbaresp", "noba"};
enum { COUNTERS = sizeof counter_names / sizeof *counter_names };
_Static_assert(4 * COUNTERS == PAGE_SIZE, "the counters fill one page");
static uint32_t counters[COUNTERS];
static unsigned counters_failed;
enum { MAIN_COUNTERS = 0xf, COUNTERS_HINT = 0x8000 }; /* the four that matter; the page holds a hint instead */

int hook_set_mode(void *wl, const char *ifname, int ifidx);

/* Replaces hook_set_mode, and remembers which chip it was for. */
int hook_set_mode_diag(void *wl, const char *ifname, int ifidx)
{
    chip = wl;
    chip_ifidx = ifidx;
    next_page = 0;
    return hook_set_mode(wl, ifname, ifidx);
}

static void copy(uint8_t *to, const uint8_t *from, size_t len)
{
    for (size_t i = 0; i < len; i++)
        to[i] = from[i];
}

static unsigned settings_page(uint8_t *data)
{
    static const char names[][16] = {"chanspec", "vhtmode", "nmode", "ampdu_ba_wsize", "ampdu_mpdu", "amsdu"};
    uint32_t values[PAGE_SIZE / 4] = {0};
    unsigned failed = 0, at = 0;
    for (; at < sizeof names / sizeof *names; at++)
        if (wlan_iovar_get(chip, names[at], chip_ifidx, &values[at], 4) != 0)
            failed |= 1u << at;
    const uint32_t band = BAND_5G;
    if (wlan_iovar_get_with(chip, "bw_cap", &band, sizeof band, answer, ANSWER_SIZE, chip_ifidx) != 0)
        failed |= 1u << at;
    copy((uint8_t *)&values[at++], answer, 4);
    if (wlan_ioctl(chip, CMD_GET_RATE, &values[at], 4, 0, chip_ifidx) != 0)
        failed |= 1u << at;
    at++;
    if (wlan_ioctl(chip, CMD_GET_PM, &values[at], 4, 0, chip_ifidx) != 0)
        failed |= 1u << at;
    copy(data, (const uint8_t *)values, sizeof values);
    return failed;
}

/* The chip's record of the router we are connected to: rates and counters. Its address is left out. If the request
 * fails, the buffer still holds the request, with the address in it, so nothing is used. */
static void read_station(const uint8_t *bssid)
{
    station_result = wlan_iovar_get_with(chip, "sta_info", bssid, 6, answer, ANSWER_SIZE, chip_ifidx);
    for (size_t i = 0; i < sizeof station; i++)
        station[i] = station_result != 0 || (i >= STATION_ADDRESS && i < STATION_ADDRESS + 6) ? 0 : answer[i];
}

/* The answer of our code in the chip, passed on as it is (it has counters and flags, no address and no key), then the
 * chip's "wpa_auth" setting. The same request has room for the record of protected management frames, which follows the
 * status. A chip without that code leaves other bytes there, so it is used only if it starts as a record does. */
static void read_security(void)
{
    security_failed = 0;
    for (size_t i = 0; i < sizeof answer; i++)
        answer[i] = 0;
    if (wlan_iovar_get(chip, SWITCH_A3_SEC_IOVAR, chip_ifidx, answer, STATUS_SIZE + sizeof(struct rxlog_record)) != 0)
        security_failed |= NO_STATUS;
    for (size_t i = 0; i < STATUS_SIZE; i++)
        security[i] = security_failed & NO_STATUS ? 0 : answer[i];
    uint32_t magic;
    copy((uint8_t *)&magic, answer + STATUS_SIZE, 4);
    rxlog_failed = (security_failed & NO_STATUS) || magic != RXLOG_MAGIC;
    for (size_t i = 0; i < sizeof rxlog; i++)
        rxlog[i] = !rxlog_failed && i < sizeof(struct rxlog_record) ? answer[STATUS_SIZE + i] : 0;
    if (wlan_iovar_get(chip, "wpa_auth", chip_ifidx, answer, 4) != 0)
        security_failed |= NO_WPA_AUTH;
    for (size_t i = 0; i < 4; i++)
        security[STATUS_SIZE + i] = security_failed & NO_WPA_AUTH ? 0 : answer[i];
}

static int is_word(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_';
}

static int is_hex(char c)
{
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
}

static int is_between(char c)
{
    return c == ' ' || c == ':' || c == '=';
}

/* The number after `name`, which must be a whole word, in "name value name value ...". The text ends at its first zero
 * or after `len` bytes; a number cut off by the latter is not used. Returns 0 if there is no such number. */
static int counter(const char *text, size_t len, const char *name, uint32_t *value)
{
    size_t end = 0;
    while (end < len && text[end])
        end++;
    for (size_t at = 0; at < end; at++) {
        if (at && is_word(text[at - 1]))
            continue;
        size_t p = at, n = 0;
        while (name[n] && p < end && text[p] == name[n])
            n++, p++;
        if (name[n] || p >= end || !is_between(text[p]))
            continue;
        while (p < end && is_between(text[p]))
            p++;
        uint32_t v = 0;
        size_t digits = 0;
        for (; p < end && text[p] >= '0' && text[p] <= '9'; p++, digits++)
            v = v * 10 + (uint32_t)(text[p] - '0'); /* wraps like the chip's own counter */
        if (!digits || p >= len || is_word(text[p]))
            continue;
        *value = v;
        return 1;
    }
    return 0;
}

/* The chip's packet aggregation counters. If they are found, none of the rest of the text is kept. */
static void read_counters(void)
{
    for (size_t i = 0; i < sizeof answer; i++)
        answer[i] = 0; /* so that nothing left from earlier requests is read as text */
    const int result = wlan_iovar_get_with(chip, "dump", "ampdu", sizeof "ampdu", answer, DUMP_SIZE, chip_ifidx);
    counters_failed = 0;
    for (unsigned i = 0; i < COUNTERS; i++) {
        counters[i] = 0;
        if (result != 0 || !counter((const char *)answer, DUMP_SIZE, counter_names[i], &counters[i]))
            counters_failed |= 1u << i;
    }
    if ((counters_failed & MAIN_COUNTERS) != MAIN_COUNTERS)
        return;
    /* The chip refused, or names them differently. Send its result and the first words of its text instead, so that we
     * can tell. Words end where an address could begin. */
    uint8_t *hint = (uint8_t *)&counters[1];
    counters_failed = COUNTERS_HINT | ((1u << COUNTERS) - 1);
    for (unsigned i = 0; i < COUNTERS; i++)
        counters[i] = 0;
    counters[0] = (uint32_t)result;
    if (result != 0)
        return;
    for (unsigned at = 0; answer[at];) {
        unsigned end = at, digits = 0;
        while (is_word((char)answer[end]))
            digits += is_hex((char)answer[end++]);
        const char next = (char)answer[end];
        if (digits >= 8 || (end > at && (next == ':' || next == '-' || next == '.') && is_word((char)answer[end + 1])))
            return; /* could be an address */
        for (; at <= end; at++) {
            if (at >= PAGE_SIZE - 4 || !answer[at])
                return;
            hint[at] = answer[at] >= ' ' && answer[at] < 0x7f ? answer[at] : ' ';
        }
    }
}

/* Replaces the empty handler of command 120. */
int hook_link_report(void *glue, void *message)
{
    const int result = wlan_command_120(glue, message);
    struct page *reply = FIELD(struct page *, message, MESSAGE_DATA);
    if (!chip || !reply || FIELD(int, glue, GLUE_STATE) != STATE_STATION ||
        FIELD(int, glue, GLUE_SUBSTATE) != SUBSTATE_CONNECTED)
        return result;
    /* The first request. If the chip doesn't answer it, don't make this thread wait for eleven more. */
    uint8_t bssid[8] = {0};
    if (next_page == 0 && wlan_ioctl(chip, CMD_GET_BSSID, bssid, 6, 0, chip_ifidx) != 0)
        return result;
    reply->magic = REPORT_MAGIC;
    reply->page = (uint8_t)next_page;
    reply->pages = PAGES;
    if (next_page == 0) {
        reply->failed = (uint16_t)settings_page(reply->data);
        read_station(bssid); /* these three now, so that all pages belong together */
        read_security();
        read_counters();
    } else if (next_page == SECURITY_PAGE) {
        reply->failed = (uint16_t)security_failed;
        copy(reply->data, security, PAGE_SIZE);
    } else if (next_page >= RXLOG_PAGE) {
        reply->failed = (uint16_t)rxlog_failed;
        copy(reply->data, rxlog + (next_page - RXLOG_PAGE) * PAGE_SIZE, PAGE_SIZE);
    } else if (next_page == AMPDU_PAGE) {
        reply->failed = (uint16_t)counters_failed;
        copy(reply->data, (const uint8_t *)counters, PAGE_SIZE);
    } else {
        reply->failed = station_result != 0;
        copy(reply->data, station + (next_page - 1) * PAGE_SIZE, PAGE_SIZE);
    }
    next_page = (next_page + 1) % PAGES;
    FIELD(int, message, MESSAGE_RESULT) = 0;
    return result;
}
