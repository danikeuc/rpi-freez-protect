# G4-5 addendum to the G4-4 status credential review

`ControlService.observe_display()` samples the stored decision under the service lock.
For a timed shower it rounds the positive monotonic time left up to seconds and
checks it against the recorded duration. Expiry returns `None` until the control
owner processes the deadline. Startup, fault and inconsistent snapshots also
return `None`. The serializer omits a payload when the countdown exceeds the PR27 wire limit
of 600 seconds in manual mode or 1800 seconds in the other modes. A successful payload describes a controller command. Its
action label is always disabled. Valve position is unobserved.

## Open integration work

- **API.** The observer has no route. Mapping an unavailable observation to a
  failed read and preserving legacy GET behavior still need endpoint tests.
- **Freshness.** Sampling time alone cannot establish the age of the last control
  decision. Producer freshness, transport delay and stale-display behavior still
  need an end-to-end contract and tests.
- **Credentials.** Status-only display and Light credentials, denial on action
  routes, inventory validation, revocation and recovery remain open as recorded in G4-4.
- **Verification.** The initial pass used fake ports. Later parser and Linux test
  evidence is recorded separately for the reviewed candidate.
