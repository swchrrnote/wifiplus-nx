/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Decrypts the router's protected management frames, which the firmware itself would drop. */
#ifndef NXWLAN_PMF_H
#define NXWLAN_PMF_H
#include "a3/sec_wire.h"
#include <stddef.h>
#include <stdint.h>

/* Call after the firmware code has accepted a new setting. */
void pmf_setting(const struct switch_a3_sec_cfg *cfg);
void pmf_wipe(void);
#endif
