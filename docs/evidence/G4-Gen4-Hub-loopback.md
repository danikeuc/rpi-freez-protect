# Gen4 observation on the test bench · 20 December 2026

This record supersedes the pending Hub connection and workstation test entries in G4-4 through G4-9. All evidence is from DaniCore. No firmware upload, controller deployment, remote CI run or hardware observation is recorded.

## Scope of the combined candidate

The comparison base is PR #28 at 714f2399821bc609d66150138dfbf9971d0c9fc3. Only firmware/gen4 and its workflow come from the reviewed PR #27 derivative based on 23444747008b98ed6c5674b23044be5e44f0762a. Neither PR was merged. The separate Hub review tree is 94ad294ec1dfbfd10e65a15163f0d9a0057259b7. The firmware review tree is f919426cca609d26fc5e01b0d3d013b136185d85. This integrated checkout also contains a loopback test, a clarification in the empty settings example and this evidence.

Gen4 uses the dedicated GET /api/v1/display/observation. Its inventory must be configured explicitly. The [reader contract](G4-6-readers.md) describes the digest format, revocation and route restrictions. Do not assign a Gen4 reader value to another service or role. The inventory and devices in this test were temporary. Existing Light, Roon, Manager authorization, control policy and recovery handling stay outside the change.

- The Hub publishes the age of the controller decision. Reading it never starts or extends the application timer. The default 30 s controller cadence informed a 45 s decision cutoff. The display budget begins before the exchange, lasts at most 5 s and is capped by decision and timer expiry. It measures decision age, not sensor freshness or valve position.
- An expired or invalid observation yields 503 and no display fields. The client also rejects mismatched replies, contradictory state, invalid framing, invalid credentials and stale generation. Removing a reader rejects its next poll. No live access was configured. An already returned observation cannot be recalled remotely. Its independent budget still applies.
- Before the additional header check, a Gen4 request sent to public /health at synthetic expiry entered status handling and made one simulated driver call. The same test returned 401 with zero calls after the change. Untagged legacy health behavior is unchanged. The new route has no control capability.
- The [firmware contract](../../firmware/gen4/MANAGED_INTEGRATION.md) describes the device side. Plain HTTP and the correlation value are suitable here for synthetic tests on loopback. They do not authenticate the Hub to a physical display. Device credentials, transport trust, NVS enrollment, physical timing, Wi-Fi and the touchscreen have not been verified by this run.

## Reproducing the paired software check

Use a disposable Linux checkout, the project test dependencies, ArduinoJson 7.2.1, and a C++11 compiler. Set ARDUINOJSON_SRC to the installed ArduinoJson src directory. The workstation run used Zig 0.13.0 to build the Linux test executable for x86_64-linux-musl, Uvicorn 0.58.0 and CPython 3.12.3. The included test uses a loopback-only socket on a temporary port, an isolated SQLite database, transient per-reader tokens, a simulated actuator and a controlled clock. The Manager transport is a test adapter. No Pi configuration file is used.

```bash
set -eu
root="$PWD"
tmp="$(mktemp -d)"
cd firmware/gen4
set -- src/model.cpp src/observation.cpp
for unit in src/managed/*.cpp; do
    [ "$unit" = src/managed/main.cpp ] || set -- "$@" "$unit"
done
c++ -std=c++11 -Iinclude -I"$ARDUINOJSON_SRC" "$@" tools/loopback/loopback.cpp -o "$tmp/probe"
PYTHONPATH="$root/src" python -B tools/loopback/loopback.py "$tmp/probe" "$tmp/results.json"
```

The ordinary client uses hub_exchange. The managed client uses ManagedDisplay::poll, a fixed Manager profile and a simulated destination mapped only to 127.0.0.1 by the socket adapter. Both use the firmware request, HTTP and JSON code. Each client passed 14 manual and 10 tests in each of automatic, weather-assisted and safe-drain modes, for 88 HTTP exchanges. No driver calls or changes to the service state occurred during these reads. The test data included the 125 ms and 250 ms limits, expiry, recovery by a new decision, removal of one reader while retaining another, and a damaged or missing inventory.

## Verification

- Hub review tree on Linux passed 1,369 tests with three platform-specific skips and one Starlette test client deprecation warning. The three skipped cases passed separately with age and a pseudo-terminal or on Windows. The Windows-only cases use mocked import data. The Linux tests use native directory persistence.
- Native Unity results were 35/35 in each of ordinary and fixture configurations. Node fixture tests passed 8/8. Synthetic isolation checker tests passed 5/5.
- Linked-image fingerprints below describe the test builds only. The observations were tested on the workstation. These images do not contain real credentials. Only the dedicated test Hub image may contain the simulated shower and drain sender. The managed target can report capability readiness to its assigned Manager.

- The integrated Linux checkout passed 1,368 tests. Two age cases passed separately. The Windows-only cases passed against the same Hub and recovery sources. One Starlette deprecation warning remains. Ruff, mypy and the documentation link check passed. The two 88-case runs produced identical case records. The totals overlap and must not be added together.

## Workstation image fingerprints

PlatformIO 6.2.0 with the pinned pioarduino 55.03.311 and Arduino-ESP32 3.3.11 toolchain, synthetic settings only. All eight linked BIN and ELF pairs passed the isolation check. The SHA-256 values refer to the BIN files.

    gen4_28 1069344 bytes sha256=6c69187f418e6b4e0e6ff634c7ac4c828ab185ff0ab7d6d24367b877c5b6e4cb
    gen4_28ct 1087888 bytes sha256=f759bc3a2d676ef6fae168e42984fae2fbaec4a50278743681550f00b9596dc9
    gen4_28_network_bench 1070272 bytes sha256=6f1959be607118a9085e00578edda63e8571329d0c7fdc211feafd93a649862a
    gen4_28ct_offline 552048 bytes sha256=197e49eaef3568eca9605ebfbd66fac402bf53b3293023f7252a7f1d41c62b6f
    gen4_28_bench 461680 bytes sha256=f9b2f7dd441f80f987dee596aaab238a15553ab5f3368af24f29c08602289970
    gen4_28_touch_probe 463152 bytes sha256=ccc018b9938640d60944ae5a8b29c5174225ef847702fa3970c7720c8d84226c
    gen4_28ct_managed 1196528 bytes sha256=8179f9a1a79a26c1df1191efbabe0349ca37aa0b27decb340904aa1e04ade750
    gen4_28ct_test_hub 1089600 bytes sha256=3d4606ed08d721330c8759eb13b5f0e4f23f93c707bf3d4582502413d308b2aa
