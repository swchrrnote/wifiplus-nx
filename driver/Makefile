# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
# Builds the part of the WPA3 driver that runs inside wlan: as the module subsdk0 for our loader, and as code for an IPS
# file (tools/wpa3_ips.py). Needs devkitA64, and chip/ built first.
ifeq ($(strip $(DEVKITA64)),)
$(error "Please set DEVKITA64, for example: export DEVKITA64=/opt/devkitpro/devkitA64")
endif
CC      := $(DEVKITA64)/bin/aarch64-none-elf-gcc
READELF := $(DEVKITA64)/bin/aarch64-none-elf-readelf
SIZE    := $(DEVKITA64)/bin/aarch64-none-elf-size
BUILD   := build
CHIP    := ../chip/build/wpa3
# Bytes each chip build takes behind the firmware image: 3 of padding, then code and zeroed data.
CHIP_CODE_SIZE      := 14943
CHIP_DIAG_CODE_SIZE := 16111
CHIP_ROM_CODE_SIZE  := 16231

# -mgeneral-regs-only: our hooks must not touch floating point registers. -mstrict-align: chip memory needs it.
FLAGS   := -march=armv8-a -mtune=cortex-a57 -mgeneral-regs-only -mstrict-align -mbranch-protection=none -mcmodel=small \
           -ffreestanding -nostdlib -Wall -Wextra -Werror
CFLAGS  := $(FLAGS) -std=gnu11 -Os -fno-builtin -fno-pic -fno-jump-tables -fno-stack-protector -fno-unwind-tables \
           -fno-asynchronous-unwind-tables -fno-common -fno-tree-loop-distribute-patterns -fstack-usage \
           -ffunction-sections -fdata-sections -Wstack-usage=320
LDFLAGS  = $(FLAGS) -static $(SCRIPTS) -Wl,--build-id=none,--gc-sections,--fatal-warnings,--orphan-handling=error \
           -Wl,-Map,$(@:.elf=.map)

HOOKS := hook_parse_rsn hook_scan_copy hook_associate hook_before_join hook_chip_event hook_firmware_loaded \
         hook_receive_eapol hook_wake_on_wlan hook_set_mode hook_host_frequency
comma := ,
OBJS  := $(addprefix $(BUILD)/,start.S.o rsn.c.o driver.c.o)

DIAG_HOOKS := hook_link_report hook_set_mode_diag
ELFS := $(BUILD)/subsdk0.elf $(BUILD)/subsdk0-diag.elf $(BUILD)/subsdk0-rom.elf
# For the IPS file, one per version of wlan. Without the hosting hook, which the channel IPS file brings itself.
VERSIONS := 20.3.0 23.6.0
IPS_ELFS := $(VERSIONS:%=$(BUILD)/ips-%.elf)
all: $(ELFS) $(IPS_ELFS)
$(ELFS): SCRIPTS := -T wlan-20.3.0.ld -T subsdk0.ld
$(IPS_ELFS): SCRIPTS = -T $(@:$(BUILD)/ips-%.elf=wlan-%.ld) -T ips.ld
$(IPS_ELFS): HOOKS := $(filter-out hook_host_frequency,$(HOOKS))
$(IPS_ELFS): $(BUILD)/start.S.o ips.ld
$(BUILD)/ips-%.elf: wlan-%.ld

# start.S carries the chip code: the diagnostic build has its own copy, with the diagnostic chip code.
$(BUILD)/start.S.o: CFLAGS += -DCHIP_CODE_SIZE=$(CHIP_CODE_SIZE) -DCHIP_BIN='"$(CHIP).bin"'
$(BUILD)/start-diag.S.o: start.S Makefile $(CHIP)-diag.bin
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DCHIP_CODE_SIZE=$(CHIP_DIAG_CODE_SIZE) -DCHIP_BIN='"$(CHIP)-diag.bin"' -c $< -o $@

$(BUILD)/start-rom.S.o: start.S Makefile $(CHIP)-rom.bin
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DCHIP_CODE_SIZE=$(CHIP_ROM_CODE_SIZE) -DCHIP_BIN='"$(CHIP)-rom.bin"' -c $< -o $@

# The start code, with the module header, goes first.
LINKED = $(filter $(BUILD)/start%,$^) $(filter-out $(BUILD)/start%,$(filter %.o,$^))

# The check stops the build if an absolute address would be stored, because nothing adjusts it at run time.
$(BUILD)/subsdk0-diag.elf: $(BUILD)/diag.c.o
$(BUILD)/subsdk0-diag.elf: HOOKS += $(DIAG_HOOKS)
# The ROM reader has the same two hooks, with its own code behind them (rom.c).
$(BUILD)/subsdk0-rom.elf: $(BUILD)/rom.c.o $(BUILD)/start-rom.S.o
$(BUILD)/subsdk0-rom.elf: HOOKS += $(DIAG_HOOKS)
$(BUILD)/subsdk0.elf: $(BUILD)/start.S.o
$(BUILD)/subsdk0-diag.elf: $(BUILD)/start-diag.S.o
$(ELFS): subsdk0.ld wlan-20.3.0.ld
$(ELFS) $(IPS_ELFS): $(filter-out %/start.S.o,$(OBJS))
	@if $(READELF) -rW $(filter %.o,$^) | grep -E 'R_AARCH64_(ABS|MOVW|TLS|.*GOT)'; then echo "absolute address found"; exit 1; fi
	$(CC) $(LDFLAGS) $(addprefix -Wl$(comma)-u$(comma),$(HOOKS)) $(LINKED) -o $@
	$(SIZE) $@

$(BUILD)/start.S.o: $(CHIP).bin
$(BUILD)/driver.c.o: ../chip/a3/sec_wire.h
$(BUILD)/diag.c.o: ../chip/rxlog.h
$(BUILD)/rom.c.o: ../chip/romdump.h
$(BUILD)/%.o: % Makefile $(wildcard *.h)
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@

clean:
	rm -rf $(BUILD)

.PHONY: all clean
