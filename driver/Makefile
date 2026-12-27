# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
# Builds subsdk0, the part of the WPA3 driver that runs inside wlan. Needs devkitA64, and chip/ built first.
ifeq ($(strip $(DEVKITA64)),)
$(error "Please set DEVKITA64, for example: export DEVKITA64=/opt/devkitpro/devkitA64")
endif
CC      := $(DEVKITA64)/bin/aarch64-none-elf-gcc
READELF := $(DEVKITA64)/bin/aarch64-none-elf-readelf
SIZE    := $(DEVKITA64)/bin/aarch64-none-elf-size
BUILD   := build
CHIP    := ../chip/build/wpa3

# -mgeneral-regs-only: our hooks must not touch floating point registers. -mstrict-align: chip memory needs it.
FLAGS   := -march=armv8-a -mtune=cortex-a57 -mgeneral-regs-only -mstrict-align -mbranch-protection=none -mcmodel=small \
           -ffreestanding -nostdlib -Wall -Wextra -Werror -DCHIP_CODE_SIZE=12823 -DCHIP_BIN='"$(CHIP).bin"'
CFLAGS  := $(FLAGS) -std=gnu11 -Os -fno-builtin -fno-pic -fno-jump-tables -fno-stack-protector -fno-unwind-tables \
           -fno-asynchronous-unwind-tables -fno-common -fno-tree-loop-distribute-patterns -fstack-usage \
           -ffunction-sections -fdata-sections -Wstack-usage=320
LDFLAGS  = $(FLAGS) -static -T subsdk0.ld -Wl,--build-id=none,--gc-sections,--fatal-warnings,--orphan-handling=error \
           -Wl,-Map,$(@:.elf=.map)

HOOKS := hook_parse_rsn hook_scan_copy hook_associate hook_before_join hook_chip_event hook_firmware_loaded \
         hook_receive_eapol hook_wake_on_wlan hook_set_mode hook_host_frequency
comma := ,
OBJS  := $(addprefix $(BUILD)/,start.S.o rsn.c.o driver.c.o)

DIAG_HOOKS := hook_link_report hook_set_mode_diag
ELFS := $(BUILD)/subsdk0.elf $(BUILD)/subsdk0-diag.elf
all: $(ELFS)

# The check stops the build if an absolute address would be stored, because nothing adjusts it at run time.
$(BUILD)/subsdk0-diag.elf: $(BUILD)/diag.c.o
$(BUILD)/subsdk0-diag.elf: HOOKS += $(DIAG_HOOKS)
$(ELFS): $(OBJS) subsdk0.ld
	@if $(READELF) -rW $(filter %.o,$^) | grep -E 'R_AARCH64_(ABS|MOVW|TLS|.*GOT)'; then echo "absolute address found"; exit 1; fi
	$(CC) $(LDFLAGS) $(addprefix -Wl$(comma)-u$(comma),$(HOOKS)) $(filter %.o,$^) -o $@
	$(SIZE) $@

$(BUILD)/start.S.o: $(CHIP).bin
$(BUILD)/driver.c.o: ../chip/a3/sec_wire.h
$(BUILD)/%.o: % Makefile $(wildcard *.h)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@

clean:
	rm -rf $(BUILD)

.PHONY: all clean
