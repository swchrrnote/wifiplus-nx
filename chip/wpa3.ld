/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Our code sits right after the firmware image, at the start of the chip's memory pool. */
ENTRY(wpa3_heap_init)
SECTIONS
{
    . = 0x20e7dc;
    wpa3_island_start = .;
    .text : { *(.text*) }
    .rodata : { *(.rodata*) }
    .data : { *(.data*) *(.bss*) *(COMMON) . = ALIGN(8); }
    . = ALIGN(8);
    wpa3_island_end = .;
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.note*) *(.ARM.attributes) }
    ASSERT(wpa3_island_end - wpa3_island_start <= 16384, "WPA3 code exceeds our 16 KiB limit")
}
