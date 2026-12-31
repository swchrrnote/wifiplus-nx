/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Our module is loaded right after Nintendo's wlan module (20.3.0). All addresses here are offsets from the start of
 * that module, so calls into it are ordinary relative branches and nothing needs relocating at run time. They come from
 * wlan-20.3.0.ld, which goes before this file on the command line. */
ENTRY(module_start)

PHDRS { text PT_LOAD FLAGS(5); rodata PT_LOAD FLAGS(4); data PT_LOAD FLAGS(6); }

SECTIONS
{
    . = MAIN_SIZE;
    module_text = .;
    .text : { KEEP(*(.text.start)) *(.text .text.*) KEEP(*(.text_host)) } :text
    module_text_end = .;

    . = ALIGN(0x1000);
    module_rodata = .;
    .rodata : { KEEP(*(.rodata.start)) *(.rodata .rodata.*) } :rodata
    /* Tables that wlan's start-up code requires of every module. Ours are empty: it exports and imports nothing. */
    .hash : ALIGN(8) { module_hash = .; LONG(1) LONG(1) LONG(0) LONG(0) }
    .dynsym : ALIGN(8) { module_dynsym = .; QUAD(0) QUAD(0) QUAD(0) }
    .dynstr : ALIGN(8) { module_dynstr = .; QUAD(0) }
    .dynamic : ALIGN(8) {
        module_dynamic = .;
        QUAD(4)  QUAD(module_hash - module_text)   /* DT_HASH */
        QUAD(5)  QUAD(module_dynstr - module_text) /* DT_STRTAB */
        QUAD(6)  QUAD(module_dynsym - module_text) /* DT_SYMTAB */
        QUAD(10) QUAD(1)                           /* DT_STRSZ */
        QUAD(11) QUAD(24)                          /* DT_SYMENT */
        QUAD(0)  QUAD(0)
    }
    module_rodata_end = .;

    . = ALIGN(0x1000);
    module_data = .;
    .data : { *(.data .data.*) . = ALIGN(16); } :data
    module_data_end = .;
    .bss (NOLOAD) : { *(.bss .bss.* COMMON) . = ALIGN(16); }
    module_bss_end = .;

    ASSERT(module_data_end > module_data, "the loader needs a data segment")
    /* Anything here would need start-up code or run-time linking, which this module does not have. */
    .unwanted : { *(.init_array*) *(.fini_array*) *(.ctors*) *(.dtors*) *(.got*) *(.plt*) *(.iplt*) *(.igot*)
                *(.rela*) *(.tbss*) *(.tdata*) }
    ASSERT(SIZEOF(.unwanted) == 0, "constructors, GOT entries or dynamic relocations are not supported")
    /DISCARD/ : { *(.comment*) *(.note*) *(.eh_frame*) }
}
