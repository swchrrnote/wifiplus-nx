/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* Our module is loaded right after Nintendo's wlan module (20.3.0). All addresses here are offsets from the start of
 * that module, so calls into it are ordinary relative branches and nothing needs relocating at run time. */
ENTRY(module_start)

/* The one place that holds the size of wlan's main in memory, and so our own start. */
MAIN_SIZE = 0x52f000;

/* Functions in main, module id f5c497999bf5524e86c76576a890a3066cc79e6f. */
wlan_deauthenticate   = 0x1e660;
wlan_receive_eapol_2  = 0x22eb4; /* second instruction, see start.S */
wlan_parse_rsn        = 0x2c0f0;
wlan_bss_get_ie       = 0x3c880;
wlan_supplicant_event = 0x3fa20;
wlan_handle_event     = 0x61040;
wlan_associate        = 0x64870;
wlan_set_wep_key      = 0x67270;
wlan_set_mode_param   = 0x6b6a0;
wlan_iovar_get_with   = 0x6f440;
wlan_ioctl            = 0x6f570;
wlan_iovar_get        = 0x6fa70;
wlan_iovar_set        = 0x6fe10;
wlan_iovar_set_int    = 0x6fff0;
wlan_wake_on_wlan     = 0xdf640;
wlan_command_120      = 0xe6e40;
wlan_firmware_failed  = 0xffdc0; /* inside the firmware loader: makes it return -1 */
wlan_channel_frequency = 0xb1130;
wlan_hosting_refused  = 0xefe68; /* inside the function that starts hosting: makes it return 0 */
wlan_free             = 0x107a00;
wlan_memcpy           = 0x117dc0;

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
