/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* The same code as in subsdk0, placed inside wlan itself, in space that wlan doesn't use. tools/wpa3_ips.py makes an IPS
 * file from it. The addresses come from wlan-<version>.ld, which goes before this file on the command line. */
ENTRY(hook_firmware_loaded)

PHDRS { text PT_LOAD FLAGS(5); rodata PT_LOAD FLAGS(4); data PT_LOAD FLAGS(6); }

SECTIONS
{
    . = free_text;
    module_text = .;
    .text : { *(.text .text.*) } :text
    module_text_end = .;
    ASSERT(module_text_end <= free_text_end, "the code does not fit")

    /* At the end of the unwind table, so that most of the table stays valid. */
    . = free_rodata_end - 0x3c00;
    module_rodata = .;
    .rodata : { *(.rodata .rodata.*) } :rodata
    module_rodata_end = .;
    ASSERT(module_rodata_end <= free_rodata_end, "the constants do not fit")

    . = free_bss;
    module_bss = .;
    .bss (NOLOAD) : { *(.bss .bss.* COMMON) } :data
    module_bss_end = .;
    ASSERT(module_bss_end <= MAIN_SIZE, "the variables do not fit")

    /* The memory for variables is only zeroed, never filled. Relocations would need Nintendo's tables. */
    .unwanted : { *(.data .data.*) *(.init_array*) *(.fini_array*) *(.ctors*) *(.dtors*) *(.got*) *(.plt*) *(.iplt*) *(.igot*)
                *(.rela*) *(.tbss*) *(.tdata*) }
    ASSERT(SIZEOF(.unwanted) == 0, "initial values, constructors, GOT entries or relocations are not supported")
    /DISCARD/ : { *(.comment*) *(.note*) *(.eh_frame*) }
}
