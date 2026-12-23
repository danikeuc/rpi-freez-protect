# G4-4 status credential integration review

The workstation checkout started clean at detached `714f2399821bc609d66150138dfbf9971d0c9fc3`. The two-service credential port is blocked at the display endpoint. This pass produced a review note only.

## Why a guard change is insufficient

At `afdd859` the display status handler calls the status serializer directly. At the candidate revision, the same GET enters `WeatherActionGate.status()`. A successful legacy poll can promote completed action receipts, expire a shower timer and issue a weather-action nonce. Timer expiry can command DRAIN. A new credential accepted by this guard would reach those operations even if every POST correctly rejected it. The nonce also occupies a slot in the pool used by existing clients.

The existing replay snapshot still issues a nonce in weather-assisted mode. Calling the underlying payload builder with `read_only=True` skips timer expiry, but still calls `weather_status()`. A weather-store read failure there can latch a persistence fault and request DRAIN. Strict observation needs a separately reviewed status read path that preserves the legacy handler's safety behavior. See [display handler](../../src/freeze_protect/api/app.py), [action gate](../../src/freeze_protect/application/weather_actions.py) and [control service](../../src/freeze_protect/application/service.py).

The Light status handler calls only `LightController.status()`. The `9e78453` reference adds per-device bearer credentials there. Applying the Light change alone would leave the requested two-endpoint integration incomplete.

## Startup and recovery

The reference startup inputs are `FREEZE_PROTECT_DISPLAY_CREDENTIALS_FILE` for the display inventory and `LIGHT_STATUS_TOKENS_FILE` for the Light inventory. Neither input is wired on this revision. A future candidate must limit display scopes to exactly `["status"]`, reject invalid or overlapping credentials before use, and preserve legacy authorization. Activation requires a separate #28 recovery review covering private inventory handling, missing files on restore, uniqueness across the two services, and revocation after restart.

## Offline checks

Two inline Python runs used FastAPI TestClient with lifespan disabled, synthetic credentials and mocked stores or controller. The local interpreter was Python 3.11.15. Both runs exited zero.

| Check on the original candidate | Observed result |
|---|---|
| Display GET with an unknown device value, then with the legacy display credential and a synthetic pending receipt | 401, then 200. The legacy GET called receipt promotion, requested the timer-expiring payload and returned a nonce. |
| Weather-assisted action gate with an inert payload and `_snapshot(read_only=True)` | Returned a nonce. |
| Light status GET with unknown, camera, legacy display and settings bearers | 401, 403, 200 and 200 respectively. The controller received exactly two status calls. |
| Unknown value in all supported credential headers, for each registered method under `/api/v1/` in both apps | All 14 display-service and 6 Light-service route/method pairs returned 401, including development simulation on the display service. |

Timer expiry and the storage-failure DRAIN path were traced in source. The probes did not run a control loop or issue actuator commands. These results characterize the baseline. Per-device acceptance, independent revocation, rejection of malformed inventories, and the final Linux suite remain unverified.
