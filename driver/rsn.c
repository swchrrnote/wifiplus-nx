/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
#include "rsn.h"

enum { METHOD_PSK = 2, METHOD_PSK_SHA256 = 6, METHOD_SAE = 8, CIPHER_CCMP = 4, CIPHER_BIP_CMAC = 6 };
enum { MANAGEMENT_PROTECTION_BITS = 0xc0 }; /* required 0x40, capable 0x80 */

struct rsn {
    size_t methods, method_count, capabilities; /* offsets into the element. capabilities is 0 if absent */
};

static unsigned read16(const uint8_t *p)
{
    return p[0] | (unsigned)p[1] << 8;
}

/* Suites are 00-0F-AC and a number. Returns that number, or -1 for a vendor's own suite. */
static int suite(const uint8_t *p)
{
    return p[0] == 0x00 && p[1] == 0x0f && p[2] == 0xac ? p[3] : -1;
}

/* Finds the lists in the element. Everything it reports lies inside the element. */
static bool find_lists(const uint8_t *ie, size_t len, struct rsn *out)
{
    if (len < 2 || ie[0] != ELEMENT_RSN || (size_t)ie[1] + 2 > len)
        return false;
    const size_t end = (size_t)ie[1] + 2;
    /* id, length, version (2), group cipher (4), cipher count (2) */
    if (end < 10 || read16(ie + 2) != 1 || suite(ie + 4) != CIPHER_CCMP)
        return false;
    const size_t ciphers = read16(ie + 8);
    size_t at = 10;
    if (!ciphers || ciphers > (end - at) / 4)
        return false;
    bool ccmp = false;
    for (size_t i = 0; i < ciphers; i++, at += 4)
        ccmp |= suite(ie + at) == CIPHER_CCMP;
    if (!ccmp || end - at < 2)
        return false;
    out->method_count = read16(ie + at);
    at += 2;
    if (!out->method_count || out->method_count > (end - at) / 4)
        return false;
    out->methods = at;
    at += 4 * out->method_count;
    out->capabilities = 0;
    if (end - at < 2)
        return true;
    out->capabilities = at;
    at += 2;
    if (end - at < 2)
        return true;
    const size_t saved_keys = read16(ie + at);
    at += 2;
    if (saved_keys > (end - at) / 16)
        return false;
    at += 16 * saved_keys;
    return end - at < 4 || suite(ie + at) == CIPHER_BIP_CMAC;
}

bool rsn_is_wpa3_only(const uint8_t *ie, size_t len)
{
    struct rsn rsn;
    if (!find_lists(ie, len, &rsn))
        return false;
    bool sae = false;
    for (size_t i = 0; i < rsn.method_count; i++) {
        const int method = suite(ie + rsn.methods + 4 * i);
        if (method == METHOD_PSK || method == METHOD_PSK_SHA256)
            return false;
        sae |= method == METHOD_SAE;
    }
    return sae;
}

void rsn_disguise(uint8_t *ie)
{
    struct rsn rsn;
    if (!find_lists(ie, (size_t)ie[1] + 2, &rsn))
        return;
    for (size_t i = 0; i < rsn.method_count; i++) {
        uint8_t *method = ie + rsn.methods + 4 * i;
        if (suite(method) == METHOD_SAE)
            method[3] = METHOD_PSK;
    }
    if (rsn.capabilities)
        ie[rsn.capabilities] &= (uint8_t)~MANAGEMENT_PROTECTION_BITS;
}

void rsn_disguise_all(uint8_t *list, size_t len)
{
    for (size_t at = 0; len - at >= 2;) {
        const size_t size = (size_t)list[at + 1] + 2;
        if (size > len - at)
            return;
        if (rsn_is_wpa3_only(list + at, size))
            rsn_disguise(list + at);
        at += size;
    }
}
