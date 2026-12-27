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
           -Wl,-Map,$(BUILD)/wpa3.map

SRCS := boot.S main.c $(addprefix a3/,clock.c crypto_rom.c crypto_symbols.S mfp.c mfp_symbols.S p256.c rx.c rx.S \
        rx_symbols.S sae.c security.c security_symbols.S supplicant.c util_symbols.S)
OBJS := $(addprefix $(BUILD)/,$(addsuffix .o,$(SRCS)))

# The diagnostic build also records protected management frames (rxlog.c). Only its main.c differs otherwise.
DIAG_OBJS := $(filter-out $(BUILD)/main.c.o,$(OBJS)) $(BUILD)/diag/main.c.o $(BUILD)/diag/rxlog.c.o

all: $(BUILD)/wpa3.bin $(BUILD)/wpa3-diag.bin

$(BUILD)/wpa3-diag.bin: $(BUILD)/wpa3-diag.elf
	$(OBJCOPY) -O binary --gap-fill 0 $< $@
	$(SIZE) $<

$(BUILD)/wpa3.bin: $(BUILD)/wpa3.elf
	$(OBJCOPY) -O binary --gap-fill 0 $< $@
	$(SIZE) $<

# Hooks are reached only through the patched firmware, so tell the linker to keep them.
HOOKS := wpa3_attach wpa3_early_attach switch_a3_rx_entry switch_a3_auth_tx_hook switch_a3_eapol_rx_hook \
         switch_a3_rsn_build_hook switch_a3_rsn_calc_hook switch_a3_rsn_parse_hook

$(BUILD)/wpa3.elf: $(OBJS) wpa3.ld
	$(CC) $(LDFLAGS) $(addprefix -Wl$(comma)-u$(comma),$(HOOKS)) $(OBJS) -o $@

$(BUILD)/wpa3-diag.elf: $(DIAG_OBJS) wpa3.ld
	$(CC) $(LDFLAGS:wpa3.map=wpa3-diag.map) $(addprefix -Wl$(comma)-u$(comma),$(HOOKS) rxlog_entry) $(DIAG_OBJS) -o $@

comma := ,

$(BUILD)/diag/%.o: % rxlog.h
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -DNXWLAN_RXLOG -c $< -o $@

$(BUILD)/%.o: %
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -c $< -o $@

clean:
	rm -rf $(BUILD)

.PHONY: clean
