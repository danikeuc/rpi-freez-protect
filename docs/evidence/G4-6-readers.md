# G4-6 and G4-7 Python Hub observation

The DaniCore isolated worktree at PR28 `714f239` extends the G4-5
`ControlService.observe_display()` and seven-field display serializer. The Hub
exposes one Gen4 operation, `GET /api/v1/display/observation HTTP/1.0`.
The reply describes the last controller decision. Valve position is unobserved.

## Synthetic workstation poll

This example builds the inputs used by the in-process tests. Give the app
factory the temporary inventory path through `gen4_readers_file`, or set
`FREEZE_PROTECT_GEN4_READERS_FILE` to that path in the test process before
loading `freeze_protect.main`. Omitting the path disables reader access.

```python
import hashlib
import json
import secrets

def make_test_reader(tmp_path):
    token = "g4r_" + secrets.token_hex(32)
    record = {
        "id": "bench01",
        "sha256": hashlib.sha256(token.encode("ascii")).hexdigest(),
        "scopes": ["status"],
    }
    path = tmp_path / "readers.json"
    path.write_text(json.dumps({"version": 1, "readers": [record]}), encoding="utf-8")
    return path, token

def poll_headers(token):
    return {
        "X-Gen4-Token": token,
        "X-Gen4-Request": secrets.token_hex(8),
        "Cache-Control": "no-store",
    }
```

Each poll carries one of each required header. The guard permits ordinary
`Host`, `Connection`, `Accept`, `Accept-Encoding`, and `User-Agent` headers.
Duplicate headers, other credential headers, query strings, and malformed
tokens or correlation IDs fail closed. The guard opens a regular file per
poll and reads at most 16 KiB plus one byte to detect overflow. Version 1
accepts only the keys in the example. IDs use 1–64 ASCII letters, digits,
hyphens or underscores and start with a letter or digit. The whole inventory
must validate. Duplicate JSON keys, reader IDs or digests, unexpected scopes,
and digests shared with configured Hub admin, display, weather-settings or
Node-RED credentials deny access. Candidate digests use constant-time
comparison. Atomic replacement or removal takes effect on the next poll.

## Decision freshness and client expiry

The control service records monotonic time under its lock when it publishes a
decision through `_set_decision`. The control loop's existing default cycle
interval is 30 seconds. A missing, nonfinite, negative, failed or regressing
publication clock invalidates telemetry. A later valid publication can restore
it. Reading the observation samples the same clock once under the lock and
never updates the publication time or processes an expired timer.

A successful 200 JSON response includes `Content-Length`, `Cache-Control:
no-store`, and exactly ten fields. The existing fields are `mode`, `command`,
`state`, `reason`, `remaining_seconds`, `action`, and `action_enabled`
(always false). The three additional fields carry correlation and freshness.

| Field | Hub value |
|---|---|
| `request_id` | Exact echo of this poll's 16 lowercase hex characters. |
| `decision_age_ms` | Elapsed monotonic time since publication, rounded up to milliseconds. The largest accepted age is 44,999. |
| `valid_for_ms` | Minimum of 5,000, the remaining decision budget (45,000 minus rounded age), and, for an active shower, the remaining timer duration rounded down to milliseconds. |

With less than one whole millisecond of validity, the Hub returns 503 without
display fields. Startup without a decision, fault, stale publication, invalid
clock and an expired or inconsistent timer also return 503. Polling invokes
neither adapters nor the legacy status, weather, receipt or nonce paths.

The client records its local monotonic start immediately before sending. At
receipt and again at rendering it checks the exact echo and requires
`0 <= elapsed_since_request_start_ms < valid_for_ms`. For example, a 2,874 ms
budget and 2,000 ms of transit leave less than 874 ms for the render queue.
At 874 ms in the queue the client must discard the observation. Each later
poll uses a fresh random correlation ID. The echo correlates responses and
provides no cryptographic authentication. Plain HTTP is scoped to isolated
workstation testing.

## Software verification

On DaniCore, Python 3.11.15 and pytest 9.1.1 passed all 76 cases across
`tests/unit/test_display_observation.py`, `tests/integration/test_gen4_observation.py`,
and `tests/unit/test_m1_service.py`. Repository Ruff checks passed.

The tests exercise the real startup factory and ASGI route, simulate HTTP/1.0
in process, and use fake clocks and drivers. They cover inventory replacement
and removal, full-inventory rejection, all protected legacy methods, exact
age and timer boundaries, an overdue producer during a 1,800-second shower,
and request-start expiry across transit and rendering. Starlette emitted one
TestClient deprecation warning. The Windows fixture substitutes the weather
identity-file write because the existing store requires POSIX directory
`fsync`. Linux persistence, the full Linux suite and native/linked Gen4
client checks remain for external verification.


## Follow-up on the public health endpoint

During the simulated expiry check an observation credential sent to /health was
ignored by the public route. The legacy status call then requested a simulated
DRAIN. A request boundary now rejects Gen4 headers and reader-shaped credentials
in legacy authentication headers outside the observation route, including mixed
credentials. The regression test covers expiry and normal health access without
Gen4 headers. Public health requests without an observer identity retain their
existing behavior. Gen4 firmware must use only the observation path.
