#!/bin/sh
set -eu

# Run from the isolated firmware/gen4 directory with the pinned packages available.
test -f platformio.ini
test ! -e include/secrets.h
test ! -L include/secrets.h
mkdir -p .pio
PLATFORMIO_BUILD_DIR="$(mktemp -d "$PWD/.pio/linked.XXXXXXXX")"
export PLATFORMIO_BUILD_DIR
(set -C; cat > include/secrets.h) <<'EOF'
#pragma once
#define WIFI_SSID "build-check-only"
#define WIFI_PASSWORD "build-check-only"
#define HUB_BASE_URL "http://127.0.0.1:8081"
#define DISPLAY_TOKEN "g4r_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
#define DEVICE_FEATURES 7
EOF
trap 'rm -f include/secrets.h' EXIT
python -m platformio run -e gen4_28 -e gen4_28ct -e gen4_28ct_managed -e gen4_28ct_test_hub -e gen4_28ct_offline -e gen4_28_network_bench -e gen4_28_bench -e gen4_28_touch_probe
nm="${PLATFORMIO_PACKAGES_DIR:-${PLATFORMIO_CORE_DIR:-$HOME/.platformio}/packages}/toolchain-xtensa-esp-elf/bin/xtensa-esp-elf-nm"
if [ ! -f "$nm" ]; then nm="$nm.exe"; fi
python tools/verify_action_isolation.py "$PLATFORMIO_BUILD_DIR" --nm "$nm"
