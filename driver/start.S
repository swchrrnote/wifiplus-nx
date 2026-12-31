/* SPDX-License-Identifier: GPL-2.0-only */
/* Copyright (C) 2026 swchrrnote */
/* What wlan's start-up code expects of a module, a few instructions that C can't express, and the chip code.
 * The module layout (NSO and MOD0) is documented by Switchbrew. */

.section .text.start, "ax", %progbits
.global module_start
module_start:
    b module_entry                  /* never run. wlan recognises this exact word */
    .word module_header - module_start
module_entry:
    brk #0

/* A section of its own, because the IPS build has no module header. */
.section .text.hooks, "ax", %progbits
/* Replaces `bl wlan_free` right after the firmware image was written. The chip's bus object is in x19 there. */
.global hook_firmware_loaded
.type hook_firmware_loaded, %function
hook_firmware_loaded:
    stp x29, x30, [sp, #-48]!
    mov x29, sp
    stp x0, x1, [sp, #16]
    str x2, [sp, #32]
    mov x0, x19
    bl chip_code_load
    mov w8, w0
    ldp x0, x1, [sp, #16]
    ldr x2, [sp, #32]
    cbz w8, 1f
    ldp x29, x30, [sp], #48
    b wlan_free
1:  /* The firmware image calls code that isn't there, so it must not start. Fail as the loader itself does. */
    bl wlan_free
    ldp x29, x30, [sp], #48
    b wlan_firmware_failed
.size hook_firmware_loaded, . - hook_firmware_loaded

/* One function in wlan is replaced at its first instruction. This runs the original: that instruction, then the
 * rest. wlan_patch.py checks that it is the same one. */
.global wlan_receive_eapol
.type wlan_receive_eapol, %function
wlan_receive_eapol:
    stp x29, x30, [sp, #-48]!
    b wlan_receive_eapol_2

/* Replaces `bl wlan_channel_frequency` in the function that starts hosting, only with wlan_patch.py --channels-149.
 * From 5745 MHz (channel 149) on, it leaves through that function's own "not started" exit instead of returning. The
 * function's frame is still on the stack then, and the exit restores everything from it. Its own section, so that it
 * goes to the end of the code and moves nothing else. */
.section .text_host, "ax", %progbits
.global hook_host_frequency
.type hook_host_frequency, %function
hook_host_frequency:
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    bl wlan_channel_frequency
    ldp x29, x30, [sp], #16
    mov w1, #5745
    cmp w0, w1
    b.lo 1f
    b wlan_hosting_refused
1:  ret
.size hook_host_frequency, . - hook_host_frequency

.section .rodata.start, "a", %progbits
    .word 0, module_name_end - module_name /* debuggers read the module's name here */
module_name:
    .ascii "nx-wlan-wpa3"
module_name_end:
    .byte 0
    .balign 4
.global module_header
module_header:
    .ascii "MOD0"
    .word module_dynamic - module_header
    .word module_data_end - module_header /* start of zeroed data */
    .word module_bss_end - module_header
    .word 0, 0                            /* no unwind information */
    .word module_object - module_header

/* wlan's start-up code keeps its record of our module here. It uses 0xd0 bytes. */
.section .data.module_object, "aw", %progbits
    .balign 16
module_object:
    .zero 0x100

/* Three bytes fill the gap between the firmware image and the code, which must start at a multiple of four. */
.section .rodata.chip_code, "a", %progbits
    .balign 8
.global chip_code
chip_code:
    .zero 3
    .incbin CHIP_BIN
    .zero CHIP_CODE_SIZE - (. - chip_code) /* the chip code's own zeroed data */
.global chip_code_end
chip_code_end:
