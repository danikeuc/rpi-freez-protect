# Gen4 Hub TLS on loopback · 21 December 2026

Scope is the PR #29 change following `2a010515ac1900dda601a5cc09a631d5e651540f`.
The [previous workstation record](G4-Gen4-Hub-loopback.md) remains the HTTP
baseline. No controller, display or Manager was deployed or queried.

## Transport and trust

The ordinary 28, 28CT, read-only network bench and managed CT use the same
[Mbed TLS client](../../firmware/gen4/include/hub_tls.h). Each observation
starts a new authenticated session. The client requires a private numeric
IPv4 HTTPS origin and an exact IP subject alternative name. The library
verifies the chain and hostname. The verification callback additionally
checks each certificate's UTC dates through the display window, including
when the ESP-IDF build omits its optional date check. The callback never
clears a verification failure. No HTTP retry or redirect is allowed.

- For an authorized test build, copy `include/hub_trust.example.h` to
  `include/hub_trust.h` under `firmware/gen4`. Supply the independently
  authenticated public Hub CA PEM and a private IPv4 SNTP server.
  Keep the local file out of Git. A missing anchor or clock prevents reads.
  The Manager CA and bearer stay separate. Never place a private key in an image.
- Ordinary readers take `HUB_BASE_URL` and `DISPLAY_TOKEN` from their local
  settings. Managed Freeze uses the existing v4 Pi URL and token fields.
  The origin format is `https://<private IPv4>[:port]`, without a trailing
  slash. The default is 443. A legacy HTTP binding cannot initiate a poll.
  The isolated simulated action image remains a separate build.
- The clock must synchronize this boot, report UTC in 2026–2099 and agree
  with boot elapsed time within two seconds. A sample expires after two hours.
  A larger step invalidates the clock until it agrees with the prior time
  line again or a new boot establishes time. SNTP assumes a trusted time
  source and network. It does not authenticate the first time sample.
- The [review listener](../../deployment/nginx/freeze-protect-gen4.conf)
  binds to `127.0.0.1:8444` only. It accepts TLS 1.2/1.3 and forwards only
  exact HTTP/1.0 observation GETs to the loopback Hub. Preserve the
  [reader inventory and header contract](G4-6-readers.md). The response
  must carry a single `Cache-Control: no-store`, JSON content type, explicit
  length and the current request ID. The one-second connection budget includes
  TLS. The two-second exchange and five-second maximum display budgets both
  include setup time. The Hub decision expires at 45 seconds.
- A physical display cannot reach loopback. A later installation needs a
  reviewed LAN binding, matching IP certificate, trusted time, per-device
  reader and a verified profile. No change was made to port 8081, controller
  rules or Pi access. Do not use legacy health or status for this check.

## Reproduce the isolated test

Use Linux with Python 3.12, project dependencies including the recovery extra
for cryptography, a C++11 compiler, Mbed TLS 3.6 development files, nginx
with TLS and ArduinoJson 7.2.1. Set `ARDUINOJSON_SRC` to its `src` directory.
Set `NGINX_BIN` if nginx is outside PATH. Use a regular user account.
The harness keeps the PID and temporary request, proxy and module files under
a disposable nginx prefix. It disables access logging and sends errors to
stderr. The test needs no system nginx directories. Run from the repository root.

```sh
cd firmware/gen4
sh tools/loopback/check-tls.sh
```

The test substitutes only local ports and temporary certificate paths in
the gateway. A separate compatibility run limits negotiation to TLS 1.2.
The probe maps its synthetic private identity to loopback. No device file,
settings header, live token, account, GPIO or serial port is required.
The Hub uses an in-memory decision and a simulated driver with a failing
spy. Application lifespan and background work are disabled. The probe
executes both firmware render functions against a text recorder. The
Manager profile and capability sink are simulated.

## Observations

The initial Linux run on 21 December 2026 at 00:14 UTC used nginx 1.28.3,
Mbed TLS 3.6.6, Python 3.12 and ArduinoJson 7.2.1. The checks cover the
candidate source in this change. GitHub Actions records each remote revision.

| Check | Result and boundary |
| --- | --- |
| 23 cases per reader | 46 passed. Valid responses painted a logical command. Unavailable frames contained neither a command nor a countdown. |
| Trust | Absent or wrong CA, expired CA, wrong IP, numeric DNS-only identity, invalid dates and missing or incorrect time produced no Hub request. |
| Freshness | A 125 ms budget worked on loopback. An injected 200 ms delay, expiry at paint, lost time, a mismatched echo, redirect and a cacheable response suppressed display. At 45 s the Hub returned 503. |
| Authorization | Revocation returned 401 while the second reader retained a valid 200. Seven ingress checks covered route, method, query, body framing, duplicate credential and mixed identity. |
| Controller | Zero simulated driver calls and unchanged controller fields across the TLS test. |
| Hardware | Installed versions, station time, Manager trust, profile assignment, Wi-Fi recovery, RAM/stack headroom and physical LCD timing remain unverified. No evidence of valve position or flow. |

## Workstation follow-up · 23 December 2026

At 00:16 UTC on Ubuntu 24.04 under WSL, the unprivileged test at `b7261cf`
stopped before the first handshake. The extracted Ubuntu nginx 1.24.0
binary tried to create its body directory below a missing `/var/lib/nginx`.
The private prefix alone did not override the packaged absolute paths.

At 00:17 UTC the test configuration in this follow-up ran with the same
unmodified binary, Python 3.12.3, Mbed TLS 3.6.6 and ArduinoJson 7.2.1.
All 46 reader cases and seven ingress checks passed. There were zero driver
calls and no controller changes. Neither system nginx directory existed
before or after the run. No production proxy, firmware or Hub policy changed.

The separate workstation check could not validate the installed Manager's
issuer. It sent no HTTP request. A matching USB identifier supplies no proof
of the installed image, assigned profile or visible screen. Those checks
remain open.

Keep this change in review. To withdraw it, revert the candidate on the
review branch and discard the temporary test directory. No installed state
requires rollback.
