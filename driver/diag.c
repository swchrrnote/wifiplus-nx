/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Only in build/subsdk0-diag.elf. Lets the probe app read what the Wi-Fi link really runs at: width, rate, retries,
 * and whether the chip secured it with WPA3.
 *
 * wlan's command 120 has a reply buffer but no code behind it, so it always fails. Here it answers with one page of
 * values per call. It only reads from the chip, only when asked, and only while connected to a router. */
#include "../chip/a3/sec_wire.h"
#include "wlan.h"

enum { STATE_STATION = 3, SUBSTATE_CONNECTED = 2, REPORT_MAGIC = 0x314c584e /* NXL1 */, PAGE_SIZE = 36 };
enum { CMD_GET_RATE = 12, CMD_GET_BSSID = 23, CMD_GET_PM = 85, BAND_5G = 1, STATION_ADDRESS = 16 };

struct page { /* the reply to one call, 0x2c bytes */
    uint32_t magic;
    uint8_t page, pages;
    uint16_t failed; /* page 0: one bit per value. Other pages: 1 if there is no data */
    uint8_t data[PAGE_SIZE];
};
enum { STATION_PAGES = 5, SECURITY_PAGE = 1 + STATION_PAGES, PAGES = SECURITY_PAGE + 1 };
enum { NO_STATUS = 1, NO_WPA_AUTH = 2 }; /* what the security page can lack */
enum { STATUS_SIZE = sizeof(struct switch_a3_sec_status) };
_Static_assert(STATUS_SIZE + 4 == PAGE_SIZE, "the security page holds the status and wpa_auth");

/* All of this is used only by the thread that handles commands and opens modes. */
static void *chip;
static int chip_ifidx, next_page, station_result;
static uint8_t answer[512]; /* the chip writes here */
static uint8_t station[STATION_PAGES * PAGE_SIZE];
static uint8_t security[PAGE_SIZE];
static int security_failed;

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
    if (wlan_iovar_get_with(chip, "bw_cap", &band, sizeof band, answer, sizeof answer, chip_ifidx) != 0)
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
    station_result = wlan_iovar_get_with(chip, "sta_info", bssid, 6, answer, sizeof answer, chip_ifidx);
    for (size_t i = 0; i < sizeof station; i++)
        station[i] = station_result != 0 || (i >= STATION_ADDRESS && i < STATION_ADDRESS + 6) ? 0 : answer[i];
}

static void read_security_value(const char *name, size_t at, size_t len, int missing)
{
    if (wlan_iovar_get(chip, name, chip_ifidx, answer, (int)len) != 0)
        security_failed |= missing;
    for (size_t i = 0; i < len; i++)
        security[at + i] = security_failed & missing ? 0 : answer[i];
}

/* The answer of our code in the chip, passed on as it is (it has counters and flags, no address and no key), then the
 * chip's "wpa_auth" setting. */
static void read_security(void)
{
    security_failed = 0;
    read_security_value(SWITCH_A3_SEC_IOVAR, 0, STATUS_SIZE, NO_STATUS);
    read_security_value("wpa_auth", STATUS_SIZE, 4, NO_WPA_AUTH);
}

/* Replaces the empty handler of command 120. */
int hook_link_report(void *glue, void *message)
{
    const int result = wlan_command_120(glue, message);
    struct page *reply = FIELD(struct page *, message, MESSAGE_DATA);
    if (!chip || !reply || FIELD(int, glue, GLUE_STATE) != STATE_STATION ||
        FIELD(int, glue, GLUE_SUBSTATE) != SUBSTATE_CONNECTED)
        return result;
    /* The first request. If the chip doesn't answer it, don't make this thread wait for ten more. */
    uint8_t bssid[8] = {0};
    if (next_page == 0 && wlan_ioctl(chip, CMD_GET_BSSID, bssid, 6, 0, chip_ifidx) != 0)
        return result;
    reply->magic = REPORT_MAGIC;
    reply->page = (uint8_t)next_page;
    reply->pages = PAGES;
    if (next_page == 0) {
        reply->failed = (uint16_t)settings_page(reply->data);
        read_station(bssid); /* these two now, so that all pages belong together */
        read_security();
    } else if (next_page == SECURITY_PAGE) {
        reply->failed = (uint16_t)security_failed;
        copy(reply->data, security, PAGE_SIZE);
    } else {
        reply->failed = station_result != 0;
        copy(reply->data, station + (next_page - 1) * PAGE_SIZE, PAGE_SIZE);
    }
    next_page = (next_page + 1) % PAGES;
    FIELD(int, message, MESSAGE_RESULT) = 0;
    return result;
}
