/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* An RSN element is the part of a router's announcement that lists its security methods. */
enum { ELEMENT_RSN = 0x30, ELEMENT_RSNXE = 0xf4 };

/* True if the element is complete, offers WPA3 with a password (method 8), offers no WPA2 with a password (methods 2
 * and 6), and uses the only ciphers our chip code knows. ie is the whole element, len everything readable there. */
bool rsn_is_wpa3_only(const uint8_t *ie, size_t len);

/* Makes such an element look like WPA2: method 8 becomes 2, and the two "protected management" bits are cleared. */
void rsn_disguise(uint8_t *ie);

/* Does that to every such element in a list. Never changes a length. */
void rsn_disguise_all(uint8_t *list, size_t len);
