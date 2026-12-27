/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Copyright (C) 2026 Bruno St John: heap and attach hooks, from a3/bootstrap.S in ios-on-switch-lmao.
 * Copyright (C) 2026 swchrrnote: early-attach hook, WPA3-only limits. */
#include "a3/abi.h"
.syntax unified
.thumb
.cpu cortex-r4
.section .text.wpa3_boot,"ax",%progbits
.extern wpa3_island_end

/* Replaces the firmware's call that creates its memory pool: start the pool after our code. */
.global wpa3_heap_init
.type wpa3_heap_init,%function
.thumb_func
wpa3_heap_init:
    push {r4, lr}
    ldr r4, =SWITCH_A3_ORIGINAL_HEAP_BEGIN
    cmp r0, r4
    bne .Lpark
    ldr r4, =SWITCH_A3_ORIGINAL_HEAP_END
    cmp r1, r4
    bne .Lpark
    ldr r0, =wpa3_island_end
    ldr r3, =0x1dfb9d
    blx r3
    pop {r4, pc}
.Lpark: /* Not the firmware we know. Stop: the host then reports that Wi-Fi failed to start. */
    dsb sy
    wfi
    b .Lpark

/* Replaces the call to 0x1e7a28 during attach. Adds our setup, then does the original call too. */
.global wpa3_early_attach
.type wpa3_early_attach,%function
.thumb_func
wpa3_early_attach:
    push {r4, lr}
    mov r4, r0
    bl switch_a3_early_attach
    mov r0, r4
    pop {r4, lr}
    ldr pc, =0x1e7a29

/* Replaces the last instructions of attach. r4 is the new driver object, or 0 if attach failed. */
.global wpa3_attach
.type wpa3_attach,%function
.thumb_func
wpa3_attach:
    push {r0-r3, r12, lr}
    mov r0, r4
    bl wpa3_initialize
    pop {r0-r3, r12, lr}
    mov r0, r4
    add sp, #68
    ldr pc, =0x1e9b93
    .ltorg
