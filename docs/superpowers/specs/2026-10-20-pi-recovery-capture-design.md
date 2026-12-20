# Pi recovery capture design

## Purpose and evidence boundary

This is the next component-specific step under the approved [system recovery
design](2026-10-20-system-recovery-bundle-design.md). It captures the *installed*
Freeze Protect and independent-light Pi state so a later Windows workstation
can seal an exact, selective bundle. The first capture neither installs software
nor establishes that a replacement Pi works. Repository files, historical
installation records, a current Pi inventory, captured bytes and physical
valve/lamp behavior remain separate evidence classes.

The historical evidence names a Raspberry Pi 4 Model B Rev 1.1 and an installed
Pi release, but the capture must freshly identify its model, OS, kernel,
service ownership, installed revisions and artifact hashes. Unknown or
inconsistent fields stop a complete capture. The 24 V valve supply and lamp
load are disconnected for the local-console operation; requested states are
DRAIN and OFF. GPIO 26/20 remain a paired output and are only observed, never
written by this collector. A readback does not prove physical position.

## Approach

| Approach | Decision |
| --- | --- |
| Reviewed exporter at the trusted Pi console, encrypted transfer, Windows sealing | Selected. It can read exact installed files and consistent data without widening remote authority. |
| Extend the forced-command SSH allowlist with arbitrary backup access | Rejected for this step; it would grant new read access to secrets and require a separate SSH-policy review. |
| Reconstruct from Git releases and hand-copied configuration | Rejected as a complete capture because it cannot prove installed bytes or a coherent database. |

The existing `freezeprotect-commission` helper remains limited to its documented
`inventory`, `status` and `diagnose-pair-gpio` read forms. The Windows side may
use those forms for safe preflight evidence if host trust is already established.
They cannot export private files. The exporter runs only at the trusted local
Pi console under a separately reviewed operator procedure; no new remote
command, service restart, GPIO access grant, or actuator route is added.

## Capture contract and classification

The exporter reads a fixed, reviewed list of installed code, unit files,
gateway configuration and runtime metadata. It does not walk arbitrary home
directories or blindly archive `/opt`. Each item records source identity,
size, SHA-256, owner/mode and a before/after stability check. Missing files,
links, unexpected file types and changed metadata are failures, not silently
skipped items. It prints only categories, digests and redacted status; no
environment values, tokens, flow contents or private paths are logged.

For `pi_freeze`, the public candidate comprises the installed Hub artifact,
paired daemon, safe Node-RED deployment template and gateway configuration.
Each public candidate must pass content classification; if exact installed
bytes contain credentials, those bytes move to private staging and a reviewed
non-secret template is recorded separately, without claiming the template was
installed.
The private candidate includes the active environment, live Node-RED
flow/settings/credential state, the Hub SQLite database and its matching
weather-identity sentinel, and any key or certificate required to restore the
same configuration. For `pi_light`, public candidates are installed controller
and driver artifacts plus non-secret integration code. Its environment,
database, role tokens and certificate material are private. The camera adapter
also runs on a separate VM; a Pi-only capture cannot assert that adapter's
installed identity or complete the Light function. V2 adds an explicit
`camera_adapter_vm` component to the Light dependency graph. Its absence is
recorded as `incomplete` until a separate VM capture exists.

The current bundle schema v1 cannot describe the Pi database and independent
light private state as mandatory component artifacts. The capture implementation
therefore introduces a versioned v2 manifest contract and matching verifier,
planner and installer support while keeping v1 bundles readable. V2 records
the required private *kinds* and their component binding in signed metadata;
individual secret filenames and values remain inside the encrypted archive.
The v2 validator rejects `freeze` or `light` as complete if any required
installed or private kind is missing. It must not relabel a v1 package as v2 or
infer a missing artifact from a Git revision. The installer refuses a complete
Light selection until both `pi_light` and `camera_adapter_vm` are captured.

## Consistency and transfer

For each live SQLite database the exporter uses SQLite's backup mechanism to
write a separate local snapshot, then checks integrity and ties it to the
observed source identity. The weather-identity sentinel is captured with its
database and checked for change around the snapshot. Node-RED files and units
are double-checked before and after copy. If a service writes during capture
or the source's journal mode cannot be read without touching application state,
the exporter stops; quiescing a service is a separate reviewed maintenance
operation. The collector does not restart, stop or reconfigure a service to
force consistency.

The owner selected an external USB disk for this handoff. Public files and a redacted
inventory may be transferred directly; private files are encrypted on the Pi
with a pinned, locally verified `age` v1.3.2 executable before they leave its
private staging area. The passphrase is entered interactively and kept outside
OneDrive. Windows verifies the capsule, decrypts it only in an access-restricted
local staging directory, validates its internal hashes and classifications,
then uses the existing bundle sealer. No plaintext secret or key goes to Git,
OneDrive, shell arguments or chat. Temporary plaintext cleanup is best-effort,
not secure erasure; the workstation staging volume must therefore be encrypted.
If this USB path is unavailable, capture stops until another specific transfer
path has its own review.

The owner selected personal OneDrive for the sealed bundle. The Windows tool
discovers and verifies the personal sync root at runtime rather than hardcoding
this workstation's current path. The sealed bundle is copied there only after
local verification. `copy_pending` is not an upload receipt. A second Windows
machine must independently download and verify it before `cloud_verified` is
recorded. Any physical restore remains a separate disconnected-load drill.

## Failure behavior and verification

The exporter writes only to its newly created local staging directory and
external transfer medium. It never overwrites a previous bundle. On missing
identity, insufficient staging space, changing source, failed SQLite integrity,
encryption failure or interrupted copy, it retains a redacted failure record
and leaves the last verified bundle untouched. No automatic retry, service
restart or safety-related rollback follows an ambiguous result.

Synthetic tests will cover exact allowlists, symlink/junction rejection,
secret redaction, SQLite snapshot consistency, a changing sentinel/flow,
classification, v1/v2 compatibility, incomplete Light dependency, interrupted
USB transfer and installer refusal of an incomplete v2 component. Python
changes run the full repository Pytest and Ruff checks. Any console script also
gets shell syntax and focused commissioning-asset checks. A simulated export
is not a live Pi capture.

Completion evidence is a fresh Pi identity and installed-file inventory, a
locally verified encrypted capture, a signed Windows bundle, a verified
second-machine download and component-specific restore receipts. Until these
exist, the component grade remains below `recoverable`; the live valve and
lamp positions remain unverified.
