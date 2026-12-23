# FP-G4-20261220 firmware integration

DaniCore working tree based on detached PR27 commit `23444747008b98ed6c5674b23044be5e44f0762a`. The comparison used local objects `afdd859fafc59598ad32e89a49902885574c29d0` (managed firmware and Manager), `e1e6159` (audit) and `714f239` (recovery).

## Hub TLS follow-up · 2026-12-21

The [TLS bench](../../docs/evidence/G4-Gen4-Hub-TLS.md) supersedes the
HTTP-only Hub transport described in the historical checks below. Both
ordinary and managed readers require a separate Hub CA, a synchronized
clock and a private HTTPS origin. A v4 record with a legacy HTTP Pi address
can still supply its other assignments. Freeze stays unavailable until
the binding is replaced through a separately verified provisioning process.
The record layout and the Manager, Light and Roon destinations are unchanged.

## Firmware and Manager contract

The default remains `gen4_28`. The two ordinary images poll Hub status. The dedicated managed CT entry point reads an existing v4 connectivity record, authenticates the Manager with its configured CA, and fetches `GET /v1/devices/self/profile` with its device bearer. An unconfigured display shows its eFuse-derived enrollment ID. A disconnected configured station retries after 30 seconds.

The managed client accepts schema 1 and two-zone schema 2 with a 120-second lease and an empty `action_features` array. Failed refresh, revision rollback, expiry or Wi-Fi generation change invalidates the lease. A verified refetch is required. Touch selects an assigned status page or Roon zone. Freeze uses the observation contract below and PR27's countdown limits.

| Destination | Requests |
| --- | --- |
| TLS-verified Hub | `GET /api/v1/display/observation` with the Gen4 read token and per-poll request ID |
| Bound Light service | `GET /api/v1/lights/status` with the Light bearer |
| Bound Roon bridge | `GET /now_playing?zone_id=<assigned-id>&battery_charging=1` |
| CA-verified Manager | Profile GET and `POST /v1/devices/self/capabilities` |

A capability report contains exactly `feature` (`freeze` or `light`), `status_ready: true` and `observed_age_ms`. A successful status read in the current generation can produce one immediate report while its age is under three seconds and its assignment is fresh. Each feature has a 30-second minimum interval between attempts. Blocked-but-assigned Freeze and Light can report readiness. A failed report is consumed. The next report requires another successful read. Only `gen4_28ct_test_hub` includes the simulated action sender and its queue.

**Remaining integration differences.** At `afdd859` the Python Manager provides enrollment, admin UI, storage, backup, profile assignment and capability ingestion. This PR27 checkout contains the firmware client and a synthetic profile fixture. Identity issuance, v4 NVS creation or replacement, and server-side report processing remain outside this pass. The firmware reads an existing record without enabling the historical USB setup or binding writer. The older stale-profile DRAIN permission and service-control clients are excluded. At `714f239`, the optional `gen4_28ct` recovery component accepts the app artifact only. Its manifest has no managed NVS or Display Manager component. Recovery of the trust anchor, device identity, assignments and status bindings remains open.

## G4-8 and G4-9 follow-up, 2026-12-20

The ordinary 28/28CT, read-only network bench, and managed CT Freeze clients issue `GET /api/v1/display/observation HTTP/1.0`. The client sends exactly one `X-Gen4-Token` (`g4r_` plus 64 lowercase hex characters), one `X-Gen4-Request` (16 lowercase hex characters generated from two fresh ESP32 random words), and `Cache-Control: no-store`. This is the only credential on the request. Ordinary images read `DISPLAY_TOKEN`. Managed Freeze reads the Pi binding token. An incompatible credential leaves Freeze unavailable. Plain HTTP is for isolated workstation tests only. The request ID correlates the reply with the current poll and provides no signature or integrity protection.

A successful response uses HTTP 200, `Content-Type: application/json`, a single positive `Content-Length`, and `Cache-Control: no-store`. The body is one object containing exactly these ten members.

| Members | Contract |
| --- | --- |
| `mode`, `command`, `state`, `reason`, `action` | PR27 display strings from the authoritative publication. A fault yields HTTP 503. |
| `remaining_seconds`, `action_enabled` | PR27 integer countdown (manual maximum 600 s, other modes 1800 s) and the literal boolean `false`. |
| `request_id` | Exact string echo of this poll's request ID. |
| `decision_age_ms` | Integer 0–44999. Round monotonic elapsed milliseconds since the last successful authoritative control decision publication **up**. The production control cycle defaults to 30 seconds. Reads never republish a decision. |
| `valid_for_ms` | Integer 1–5000. Take the minimum of 5000 and `45000 - decision_age_ms`. For a timed shower also take the minimum with the **floored** positive milliseconds until its existing monotonic deadline. |

Missing publication, invalid clock, stale decision, expired timer, fault or zero budget yields HTTP 503 without display status. Reading must never trigger control work or extend the deadline. The display discards a mismatched reply and spends the budget from request **start**, including transport, other service work, queue and rendering delay. At equality the observation expires. The UI checks between periodic paints. Freeze readiness also requires a fresh observation in the current connection generation, subject to the existing Manager report rules.

The Gen4-side Hub test double reads an injected publication and clock on loopback. The run for this follow-up passed eight Node cases across the observation, simulated Hub and Manager fixtures and five synthetic image-policy cases. C++ host execution, firmware linking, and integration with the production Hub implementation require separate verification. All native and linked results and hashes below predate G4-8/G4-9.

## Post-review verification on DaniCore

The companion Hub candidate is based on 714f239 with observation tree 94ad294ec1dfbfd10e65a15163f0d9a0057259b7. Its regular HTTP API was exercised on loopback with temporary databases, two independent readers, simulated actuators and an injected clock. Both the ordinary Hub exchange and the managed Freeze dispatcher used the same request builder, HTTP parser and observation parser as the device. Manager assignment and report handling were simulated. Only the loopback socket was reachable from the test adapter.

All 88 exchanges passed in manual, automatic, weather-assisted and safe-drain modes. There were zero driver calls during observation. The final C++ state check rejects impossible command, mode, state or timer combinations. Both Unity configurations passed 35/35. These results supersede the earlier serializer checks below. See the combined candidate evidence for binary hashes and exact scope. Device provisioning, screen behavior and physical timing remain untested. In ordinary builds the DISPLAY_TOKEN macro must contain the new reader value, never a legacy display credential.

## Historical offline evidence

| Check | Result in this checkout |
| --- | --- |
| Node 24.22.1, Hub and Manager fixtures | 6 passed on loopback, including wrong CA, rejected method, reconnect and simulated Hub actions |
| Image and ELF policy tests | 4 passed using synthetic inputs. An initial byte-escaping error rejected valid synthetic headers and was corrected before the passing run. |
| PlatformIO 6.2.0 source selection | Resolved all 10 environments. Of the 8 ESP32 images only the fixture selects `action.cpp`. Only the managed image selects `managed/main.cpp`. |
| Espressif GCC 14.2.0 (20260121), ESP32-S3 | Compiled ordinary and fixture instantiations of the production Hub request code into temporary objects. Only the fixture object contained the two POST lines. Syntax checks passed for the managed dispatcher, report builders, v4 record reader, touch interpreter, new Unity managed cases and TLS transport against Arduino-ESP32 3.3.11 headers. |
| Ruff, shell syntax and whitespace | Checked in this workspace |
| Host Unity on DaniCore, 2026-12-20 | 31/31 native and 31/31 native_fixture with Zig 0.13, Unity 2.6.1 and ArduinoJson 7.2.1. Standalone host compiler with the production dispatcher, simulated transport and separate fixture flag. |
| Linked images on DaniCore, 2026-12-20 | 8/8 BIN and ELF pairs passed the isolation checker, including the positive test_hub control. Versions and local image hashes below. No upload. |

The firmware-native cases use the production poll dispatcher and request formatters with an in-process recording transport. Cases cover malformed and stale profiles, navigation touches, reconnect, failed reads, failed reports and absence of replay. The follow-up used preloaded libraries in a disposable build directory. The Node TLS result covers the fixture client. Device TLS, reconnect timing and display behavior remain unverified.

## Reproduce the offline checks

Use a fresh disposable checkout with networking disabled and a preloaded cache. Required versions are PlatformIO 6.2.0, native 1.2.1, Unity 2.6.1, pioarduino 55.03.311, Arduino-ESP32 3.3.11, Espressif Xtensa 14.2.0+20260121, ArduinoJson 7.2.1, SdFat 2.3.0 and GFX4dESP32 commit `2a36bda388985608a0d5ea64746f5d1b100d268b`. Run from `firmware/gen4` with the native host compiler available.

```sh
python -m platformio --version
node --test tools/test-hub.test.mjs tools/test-manager-fixture.mjs tools/test-observation.mjs
python tools/test_image_isolation.py
python -m platformio test -e native -e native_fixture
sh tools/check-linked.sh
```

The last command requires an absent local settings header. It creates dummy settings, builds all eight images in a new directory, then checks the linked bytes and defined ELF symbols there. It prints each passing image's size and SHA-256. The workflow also builds the unprovisioned targets and rebuilds offline and managed with a deliberately uncompilable settings header.

## Independent workstation checks, 2026-12-20

The initial clean checkout lacked cached libraries. The follow-up used the cached dependencies in an isolated copy and invoked PlatformIO through its Python environment. No live settings were used. All 34 listed build inputs and 37 listed host inputs matched the reviewed sources. These are local results with dummy settings. Neither remote CI nor provisioning or hardware behavior was verified for this patch.

- Manager afdd859, synthetic database and in-process requests. Both C++ capability bodies were accepted. The firmware accepted three expected profiles and refused the fourth profile carrying action permission.
- Hub 714f239 plus the separate observer candidate, Git tree ff8524547681c056fa46e37cd610e08ba4a4902d. The production C++ parser accepted seven generated status frames, rejected three malformed countdowns and never granted start. Two expired timers produced no snapshot. This is a serializer check only.
- Keep the client on isolated fixtures. The existing display GET in 714f239 can promote receipts or expire a timer and request DRAIN. No read-only observer route is bound. Producer freshness, separate credentials, revocation and replacement device enrollment are still open. No safety certification is implied.

Local firmware.bin measurements for this review only

    gen4_28 1066096 bytes sha256=c9380cbe33e41f31f3fcca51f53d6d5810917003854abda0b28fab7f61b2c4dc
    gen4_28ct 1084576 bytes sha256=ef7141a7f09e7f062a51de8aa57899badc1ce4f418b6a87b34ef91923b597ffc
    gen4_28_network_bench 1066992 bytes sha256=0de317bee61e1d064e9c2793d17fc8079a8d3204f744a369900dfdb6a849196e
    gen4_28ct_offline 551888 bytes sha256=d44a9ba338e5af686beaff9bfbeb50ae20fec2d0155141c6b734caf0a858fa0e
    gen4_28_bench 461680 bytes sha256=cf4782182c96095480c7fcb5322d864612ebcd845402b7d2dd7001ed024aefd0
    gen4_28_touch_probe 463152 bytes sha256=ae9dcdf1226840d867b5665732dd6a45468b26bb4e3c53de190f558acbce1560
    gen4_28ct_managed 1193712 bytes sha256=1812761a4444dd6f04c88a2106812bda64cdc18bebdcffc3f97e15a5e42a99cd
    gen4_28ct_test_hub 1089472 bytes sha256=92f99114dfad43b524eaa678c0a5ef140a00fe4db541914fdb9a01e6c91a7a93
