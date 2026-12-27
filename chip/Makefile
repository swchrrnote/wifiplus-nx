# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 swchrrnote
# Builds the WPA3 code for the Wi-Fi chip (Arm Cortex-R4). Needs devkitARM.
ifeq ($(strip $(DEVKITARM)),)
$(error "Please set DEVKITARM, for example: export DEVKITARM=/opt/devkitpro/devkitARM")
endif
CC      := $(DEVKITARM)/bin/arm-none-eabi-gcc
OBJCOPY := $(DEVKITARM)/bin/arm-none-eabi-objcopy
SIZE    := $(DEVKITARM)/bin/arm-none-eabi-size
BUILD   := build

FLAGS   := -mcpu=cortex-r4 -mthumb -mfloat-abi=soft -mno-unaligned-access -ffreestanding -nostdlib -Wall -Wextra \
           -Werror -I. -DSWITCH_A3_SECURITY=1 -DSWITCH_A3_ROM_LIBC=1
CFLAGS  := $(FLAGS) -Os -fno-builtin -fno-stack-protector -fno-unwind-tables -fno-asynchronous-unwind-tables \
           -ffunction-sections -fdata-sections -Wno-unterminated-string-initialization
LDFLAGS := $(FLAGS) -T wpa3.ld -Wl,--build-id=none,--gc-sections,--fatal-warnings,--no-warn-rwx-segments \
           -Wl,-Map,$(BUILD)/wpa3.map,--wrap=switch_a3_wpa_plumb_tk

SRCS := boot.S main.c pmf.c $(addprefix a3/,clock.c crypto_rom.c crypto_symbols.S mfp.c mfp_symbols.S p256.c rx.c rx.S \
        rx_symbols.S sae.c security.c security_symbols.S supplicant.c util_symbols.S)
OBJS := $(addprefix $(BUILD)/,$(addsuffix .o,$(SRCS)))

# The diagnostic build also records protected management frames (rxlog.c). Its main.c and pmf.c are built to count.
DIAG_OBJS := $(filter-out $(BUILD)/main.c.o $(BUILD)/pmf.c.o,$(OBJS)) \
             $(addprefix $(BUILD)/diag/,main.c.o pmf.c.o rxlog.c.o)
# The ROM reader build is the diagnostic one, and its main.c can also copy the chip's ROM (romdump.h).
ROM_OBJS  := $(filter-out $(BUILD)/diag/main.c.o,$(DIAG_OBJS)) $(BUILD)/rom/main.c.o

all: $(BUILD)/wpa3.bin $(BUILD)/wpa3-diag.bin $(BUILD)/wpa3-rom.bin

$(BUILD)/wpa3-rom.bin: $(BUILD)/wpa3-rom.elf
	$(OBJCOPY) -O binary --gap-fill 0 $< $@
	$(SIZE) $<

$(BUILD)/wpa3-diag.bin: $(BUILD)/wpa3-diag.elf
	$(OBJCOPY) -O binary --gap-fill 0 $< $@
	$(SIZE) $<

$(BUILD)/wpa3.bin: $(BUILD)/wpa3.elf
	$(OBJCOPY) -O binary --gap-fill 0 $< $@
	$(SIZE) $<

# Hooks are reached only through the patched firmware, so tell the linker to keep them.
HOOKS := wpa3_attach wpa3_early_attach switch_a3_rx_entry switch_a3_auth_tx_hook switch_a3_eapol_rx_hook \
         switch_a3_rsn_build_hook switch_a3_rsn_calc_hook switch_a3_rsn_parse_hook pmf_entry pmf_tx_entry

$(BUILD)/wpa3.elf: $(OBJS) wpa3.ld
	$(CC) $(LDFLAGS) $(addprefix -Wl$(comma)-u$(comma),$(HOOKS)) $(OBJS) -o $@

$(BUILD)/wpa3-diag.elf: $(DIAG_OBJS) wpa3.ld
	$(CC) $(LDFLAGS:wpa3.map=wpa3-diag.map) $(addprefix -Wl$(comma)-u$(comma),$(HOOKS)) $(DIAG_OBJS) -o $@

$(BUILD)/wpa3-rom.elf: $(ROM_OBJS) wpa3.ld
	$(CC) $(LDFLAGS:wpa3.map=wpa3-rom.map) $(addprefix -Wl$(comma)-u$(comma),$(HOOKS)) $(ROM_OBJS) -o $@

comma := ,

$(BUILD)/main.c.o $(BUILD)/pmf.c.o: pmf.h
$(BUILD)/diag/%.o: % rxlog.h pmf.h
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DNXWLAN_RXLOG -c $< -o $@

$(BUILD)/rom/%.o: % rxlog.h romdump.h pmf.h
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DNXWLAN_RXLOG -DNXWLAN_ROMDUMP -c $< -o $@

$(BUILD)/%.o: %
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@

clean:
	rm -rf $(BUILD)

.PHONY: clean
