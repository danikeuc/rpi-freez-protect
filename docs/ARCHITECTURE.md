# System architecture

This diagram shows the v1.4.0 control paths and dated installation topology. The
[deployment ledger](PROJECT_STATE.md) records dated observations. A release
tag, the Pi checkout, a running package, an output level and a valve position
are separate evidence. Use the current scoped diagnostics for operating state.

## Active control path

```mermaid
flowchart TD
    K["Waveshare ESP32-S3 dial"] --> N["Shower gateway 8081"]
    N --> H["Hub 8000 · SQLite"]
    W["Open-Meteo · 5 local minima"] --> H
    P["PT100 via MAX31865"] -->|telemetry in weather_assisted| H
    H --> R["Node-RED 1880"]
    R -->|fixed client and Unix socket| D["Paired daemon · 60 s lease"]
    D --> G["BCM 26 and 20"]
    G -. physical evidence required .-> V["Relay contacts and both valves"]
    K --> L["Light gateway 8082"]
    U["UniFi Protect"] --> M["VM · Protect MCP adapter"]
    M --> T["Camera-only TLS 8443"]
    T --> C["Light controller 8002 · SQLite"]
    L --> C
    C --> E["Light executor · BCM 21"]
    E -. load evidence required .-> B["Lamp"]
    K --> RC["Roon bridge · separate media path"]
```

The Waveshare dial switches between shower, Roon and, on compatible configurations, light pages. The Roon path
is implemented in the separate
[`roon-knob`](https://github.com/danikeuc/roon-knob) and
[`roon-control`](https://github.com/danikeuc/roon-control) repositories. It has
no authority over the Pi relay daemon.

## Component ownership

| Component | Owns | Interface and exposure | Failure behavior |
| --- | --- | --- | --- |
| Waveshare dial | User interaction and displayed Hub status | Status/history reads and authenticated revision-bound actions through trusted-LAN Nginx | Shows unavailable/unknown and disables valve action when status is unavailable |
| Nginx | LAN gateway allowlist | Port `8081`; seven exact display paths, including scoped weather settings/history | Rejects every other route; the Hub and Node-RED remain loopback-only |
| Hub | Operating mode, 60-600-second manual timing, weather policy, audit/history state | FastAPI on `127.0.0.1:8000`; separate admin/display/Node-RED tokens | Requests `DRAIN` on startup, expiry and command failure |
| Node-RED | Authenticated translation to the fixed GPIO client | One loopback `POST` route; no policy timer and no individual GPIO nodes | Rejects invalid token/command and reports failures to the Hub |
| Paired GPIO daemon | Sole writer of GPIO26/20 and paired readback | Root-controlled Unix socket under `/run/freeze-protect` | Starts high/high, enforces a 60-second lease while running and retries unverified DRAIN |
| Relays and valves | Electrical and hydraulic movement | BCM 26 and 20 drive separate active-low relay inputs | Physical result requires direct observation or position feedback |

## Operating modes

| Mode | Idle state | Can start `SUPPLY` | Inputs that can start it |
| --- | --- | --- | --- |
| `safe_drain` | `SAFE_DRAIN` | No | None |
| `manual_timed` | `MANUAL_DRAIN` | Yes, selected 60-600 seconds (default 600) | One authenticated deliberate display action |
| `weather_assisted` | `USER_OFF` or manual idle/DRAIN | Yes, weather AUTO or bounded manual fallback | Enabled and eligible AUTO without inhibition, or deliberate START under policy |
| `automatic` | `FROST_PROTECTION` until sensor/forecast gates pass | Yes | Commissioned healthy PT100/MAX31865 and eligible seven-day forecast |

In `weather_assisted`, enabling the saved preference is a control action.
Five eligible local minima (each at least 5.0 °C) with no inhibition can
cause continuous AUTO even without a new START. A `cold_forecast` DRAIN
can revert to AUTO on a later refresh. A durable STOP instead keeps
`USER_OFF` until a fresh deliberate START, subject to all fault gates.
A manual interval is bounded to 60–600 seconds in whole minutes. It must
return to DRAIN before a later cycle can enter AUTO. PT100 is informational
in this mode. See the [weather contract](operations/weather-assisted-shower.md).
The [startup readiness receipt](evidence/2026-10-11-shower-history-install.md)
records an earlier USER_OFF observation, not a permanent state.

Pi 1.3.1 adds a paired-v2 DRAIN readiness gate before Hub startup: retry only
refused connections within a 60-second acceptance window, with a 75-second
systemd outer startup limit. This retains the Hub startup DRAIN and fault latch.
The actual installed systemd change is additive; package and checkout identities
are separately recorded in [installation evidence](evidence/2026-10-11-shower-history-install.md).

## Display temperature telemetry

The authenticated display status includes only `pipe_temperature_c` and
`sensor_health` for temperature. The numeric value is present only when the
reading is healthy and fresh; otherwise it is JSON `null`. Health is reported
as `HEALTHY`, `STALE`, `INVALID`, or `CALIBRATION_REQUIRED`. Non-automatic
modes use `TemperatureTelemetrySampler` at a five-second cadence. Automatic
mode uses `ControlService.last_reading`; the sampler is absent in that mode, so
the temperature source has one reader at a time. A reading at least 15 seconds
old is `STALE`, and a failed sample clears the numeric value rather than
reusing an earlier reading. MAX31865 diagnostics remain administrator-only.

This display telemetry has no control authority. In `manual_timed`, temperature
does not start, extend, stop, or authorize `SUPPLY`; showing a reading does not
set `sensor_commissioned`. Automatic-policy use still requires its separate
sensor commissioning.

## Paired output contract

| Logical command | BCM 26 | BCM 20 | Intended plumbing path |
| --- | ---: | ---: | --- |
| `DRAIN` (`0` in the dial UI) | high | high | `Tuš` to `Izpust` |
| `SUPPLY` (`1` in the dial UI) | low | low | `Dovod` to `Tuš` |

Mixed levels are illegal. A command receipt and `pinctrl` readback establish the
software output state only. They do not establish relay contact state, valve
movement or the plumbing path.

## Trust and secret boundaries

- Admin, display and Node-RED tokens are independent and stored outside Git.
- The dial stores separate display and restricted weather/history credentials;
  the PIN-protected browser admin proxy does not expose them to JavaScript.
- The restricted SSH identity has four commissioning forms and three
  separately gated maintenance forms. The [commissioning contract](../deployment/workstation-codex/CODEX_COMMISSIONING_PROMPT.md)
  defines the exact allowlist. Only documented read-only forms belong in a
  review. No shell, forwarding, GPIO group or environment access.
- Node-RED is bound to loopback. Its exported flow is versioned here, while the
  deployed active flow and runtime versions remain separate evidence.
- Keep the shower, light and camera gateways on trusted local networks.
  Never forward ports 8081, 8082 or 8443 to the internet.

## Active and historical sources

The active dial firmware does not live in this repository. Current display
commissioning is in
[`deployment/DISPLAY_COMMISSIONING.md`](../deployment/DISPLAY_COMMISSIONING.md).
The source under `firmware/crowpanel` and
[`deployment/CROWPANEL_COMMISSIONING.md`](../deployment/CROWPANEL_COMMISSIONING.md)
is retained as historical/rollback material and is not provisioned with the
active display token.

## Required failure validation

The live paired daemon can enforce loss of Hub renewal. Its own stall or
loss of power removes that assurance. A masked write does not establish
electrical edge timing, relay contacts or the hydraulic path. Observe
communication loss, process death and hang, boot before line ownership and
each independent supply loss/restore separately. Keep the hardware gates in
[commissioning](../deployment/COMMISSIONING.md) in force.

Both controllers depend on the [time readiness gate](../deployment/time-sync/README.md).
Late synchronization alone does not start controllers after a failed gate.
The Hub also checks Node-RED DRAIN readiness. These are separate checks.

## Independent lighting

[Installation evidence](evidence/2026-10-15-light-runtime-activation.md)
records the VM Protect MCP adapter forwarding person events through the
[camera-only gateway](../deployment/lighting/install/light-camera.conf)
directly to the light controller. The Node-RED lighting template is an
inactive alternative. The [Dial gateway](releases/v1.4.0.md) uses port 8082.
Shower and weather retain port 8081. The services share a Pi and time
dependency. The light service has its own SQLite store and no valve authority.

The GPIO21 executor uses a three-second renewable ON lease while running.
[Retained ON after executor failure](evidence/2026-10-15-light-retained-on-acceptance.md)
is accepted only for the light. Physical load and power recovery remain
separate acceptance questions. Verify current event delivery independently.
