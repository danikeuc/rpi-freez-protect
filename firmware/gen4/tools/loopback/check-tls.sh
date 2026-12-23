#!/bin/sh
set -eu
# Run from firmware/gen4. No Wi-Fi settings, PlatformIO upload or app startup.
test -f platformio.ini
: "${ARDUINOJSON_SRC:?Set ARDUINOJSON_SRC to the pinned ArduinoJson 7.2.1 src directory}"
test -f "$ARDUINOJSON_SRC/ArduinoJson.h"
build="$(mktemp -d)"
trap 'rm -rf "$build"' EXIT
# Compile the actual LCD text functions, substituting only their hardware and clock.
for target in ordinary managed; do
    source=src/main.cpp
    if [ "$target" = managed ]; then source=src/managed/main.cpp; fi
    sed -n '/^void text(int x/,/^}  \/\/ namespace/{ /^}  \/\/ namespace/!p; }' \
        "$source" > "$build/$target.inc"
    test "$(grep -c '^void render(' "$build/$target.inc")" = 1
done
set -- src/model.cpp src/observation.cpp
for unit in src/managed/*.cpp; do
    [ "$unit" = src/managed/main.cpp ] || set -- "$@" "$unit"
done
c++ -std=c++11 -Iinclude -I"$ARDUINOJSON_SRC" -I"$build" "$@" \
    tools/loopback/tls_probe.cpp -lmbedtls -lmbedx509 -lmbedcrypto -o "$build/probe"
PYTHONPATH="$PWD/../../src" python -B tools/loopback/tls.py "${NGINX_BIN:-nginx}" "$build/probe"
