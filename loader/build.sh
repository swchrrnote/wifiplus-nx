#!/usr/bin/env bash
# Copyright (c) 2026 swchrrnote
# SPDX-License-Identifier: GPL-2.0-only
#
# Builds only Atmosphere's loader.kip, with nx-wlan-loader.patch applied.
#
#   build.sh [--stock] <atmosphere checkout> <output.kip>
#
#   --stock   build the unmodified loader instead, for comparison
#
# The checkout must be clean, at commit 5a18bc2 (Atmosphere 1.12.3) and have LF line endings. Use a copy: this
# script leaves the patch applied and the build files in place.
# Needs a devkitPro shell with devkitA64 and libnx. JOBS sets the number of parallel jobs (default 8).
set -euo pipefail

commit=5a18bc2
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

stock=0
if [ "${1:-}" = "--stock" ]; then stock=1; shift; fi
if [ $# -ne 2 ]; then sed -n '5,14p' "$0" | sed 's/^# \{0,1\}//'; exit 2; fi
ams=$(cd "$1" && pwd)
out=$2

export DEVKITPRO=${DEVKITPRO:-/opt/devkitpro}
export DEVKITARM=${DEVKITARM:-$DEVKITPRO/devkitARM}
export DEVKITA64=${DEVKITA64:-$DEVKITPRO/devkitA64}
export PATH="$DEVKITPRO/tools/bin:$DEVKITA64/bin:$PATH"

case "$(git -C "$ams" rev-parse HEAD)" in
    "$commit"*) ;;
    *) echo "error: $ams is not at Atmosphere commit $commit" >&2; exit 1 ;;
esac
if [ -n "$(git -C "$ams" status --porcelain)" ]; then
    echo "error: $ams has local changes, use a clean checkout" >&2; exit 1
fi

if [ $stock -eq 0 ]; then
    git -C "$ams" apply --whitespace=nowarn "$here/nx-wlan-loader.patch"
fi

# Keep the path of the checkout out of the kip, so that it does not depend on where it was built.
real=$ams
if command -v cygpath > /dev/null; then real=$(cygpath -m "$ams"); fi
settings="-ffile-prefix-map=$real=."

# libnx 4.12.0 is older than what this Atmosphere version expects. See libnx_compat.h.
if ! grep -qs FsStorageForBatchRead "$DEVKITPRO/libnx/include/switch/services/fs.h"; then
    settings="$settings -include $here/libnx_compat.h"
fi

# The same options as Atmosphere's own nx_release target, plus $settings.
make -C "$ams/stratosphere/loader" -f system_module.mk -j"${JOBS:-8}" \
    ATMOSPHERE_MAKEFILE_TARGET=nx_release ATMOSPHERE_BUILD_NAME=release \
    ATMOSPHERE_BOARD=nx-hac-001 ATMOSPHERE_CPU=arm-cortex-a57 \
    ATMOSPHERE_BUILD_SETTINGS="$settings"

mkdir -p "$(dirname "$out")"
cp "$ams/stratosphere/loader/out/nintendo_nx_arm64_armv8a/release/loader.kip" "$out"
echo "built $out ($(stat -c %s "$out") bytes)"
