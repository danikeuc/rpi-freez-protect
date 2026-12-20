# System recovery bundle design

## Status and scope

The bundle architecture was approved in chat on 2026-10-20. This is the first
subproject of a two-part recovery effort. It defines how to capture, verify and
rehearse a known installation before building the separate Windows installer.
The later installer will offer **Light**, **Freeze Protect** and **Roon** as
selectable functions and consume the bundle contract defined here. Its user
interface and write procedures require their own spec and review.

The owner wants to recover the Pi, Synology Docker Bridge, round Waveshare Dial
and optional 4D Systems gen4-ESP32-28CT display after hardware loss. Windows is
the preparation workstation; OneDrive is the off-host destination. A package
is useful only when its exact artifacts, private state and recovery instructions
survive loss of the original Pi or Synology. Source tags alone are insufficient.

## Evidence boundary and starting point

The recovery collector must distinguish a repository revision, a packaged
artifact, an observed running service, a device readback and physical behavior.
None proves the next. Its initial ledger must mark unknowns explicitly:

| Component | Existing evidence | Missing before a known-good capture |
| --- | --- | --- |
| Pi shower and light | The v1.4.0 source release and light installation records exist. The release notes say publication did not upgrade the whole Pi. | Fresh installed file hashes, service/config inventory, runtime versions, consistent private data backup and safe-state receipt. |
| Synology Roon Bridge | Its HTTP status recently reported a connected Roon service and a candidate source identity. | Current Docker image digest or exported image hash, Compose/config identity and a consistent `/data` snapshot. |
| Round Waveshare ESP32-S3 Dial | An application-only image and independent flash verification were recorded. Playlist credentials were subsequently restored into NVS. | Fresh firmware/device identity and a current private NVS or credential reprovisioning backup. |
| gen4-ESP32-28CT | The owner identified the 2.8-inch CT model and accepted its read-only `SAMO PRIKAZ` application. | Exact current application digest and device identity captured for this bundle. |

Historical values remain evidence with their original dates, never defaults for
a new capture. The collector must not label a component recoverable because the
associated repository builds or because its status endpoint answers.

## Approaches considered

1. **Verified manifest plus component bundles (selected).** Preserve exact
   artifacts and consistent private state by component. This permits selective
   recovery and a clear evidence grade without assuming that all devices can be
   restored at once.
2. **Whole-disk images only.** Simple to capture but tied to storage geometry,
   difficult to inspect, likely to copy secrets into the same cloud object and
   unable to prove the separate Docker and ESP state.
3. **Rebuild everything from Git and latest package feeds.** Easy to automate,
   but does not reproduce the deployed Docker image, Pi settings, NVS or tokens;
   moving dependencies would make an emergency rebuild unpredictable.

The selected approach may include a full image as an additional private rescue
artifact, but it cannot replace the verified manifest and component-level
restore test.

## Bundle contract

Each immutable bundle has a generated ID and a versioned manifest. A new
capture creates a new ID; it never edits the previous known-good bundle.
The manifest records each component's role, hardware model and non-secret
identity, source revision, exact artifact path, size, SHA-256, capture time,
capture method, dependency IDs, expected installer input and evidence grade.
It records the hash and size of the encrypted private archive without exposing
the secret contents. A component omitted from the capture is `not_selected`;
an attempted but incomplete capture is `incomplete`, never silently omitted.

The manifest and its artifact hashes detect corruption. To protect against a
replaced manifest, the completed bundle also has a detached signature whose
verification key is pinned in the Windows verifier; the signing key stays
outside OneDrive. An unsigned bundle may be inspected but cannot be marked
`verified` or supplied to the later installer. Key generation, backup and
rotation need a documented local operator procedure before first use.

The directory layout is stable and deliberately small:

```text
<bundle-id>/
  manifest.json
  manifest.sig
  public/             exact distributable binaries, image exports, instructions
  private.age         encrypted settings, credentials and private snapshots
  receipts/           redacted capture and restore-test results
```

`private.age` uses authenticated age passphrase encryption. The passphrase is
created and stored in the owner's password manager outside the OneDrive bundle
folder. It is never an argument in a process list, manifest field, log, Git
commit or chat. The Windows tool accepts it interactively, uses a private
staging directory and removes decrypted working copies after verification;
it does not claim secure erasure of filesystem or cloud history. Any artifact
that may embed credentials
belongs in the private archive even if it is called a firmware or image file.
The collector performs a content-classification preflight before placing an
artifact in `public/`.

OneDrive is a destination, not the source of truth during capture. The
collector first builds in a private local staging directory, verifies every
hash and signature, then copies the sealed bundle to a new OneDrive directory.
It reports `uploaded` only after the local sync client confirms completion.
It reports `cloud_verified` only after an independent remote download, through
the OneDrive API or a second Windows machine, matches the manifest and
signature. Failure
to confirm sync leaves the local sealed copy intact and the cloud status
`unverified`. The operator also retains the decryption and signing-key recovery
material outside that OneDrive folder.

## Component capture boundaries

The Windows collector performs read-only discovery and produces a capture
checklist. It does not expand the `freezeprotect-commission` SSH allowlist or
install Codex on the Pi. Where the restricted helper cannot obtain a consistent
backup, a reviewed script runs at the trusted local Pi console with loads
disconnected. It captures installed artifacts, service unit/config hashes,
runtime/package versions, Node-RED flow and package identity, and consistent
controller data snapshots. Secret values go directly into private staging;
diagnostic receipts contain only categories, hashes and safe status fields.

For Synology, the operator captures the exact Docker image or digest, Compose
file and a consistent snapshot of the bind-mounted Bridge data. Stopping or
quiescing the Bridge for the snapshot is a separate guided maintenance step;
the collector does not assume a live file copy is consistent. A source commit
or `/status` version alone cannot replace the Docker image and data snapshot.

For the Waveshare Dial, the capture records the ESP32-S3 model, verified MAC,
flash geometry, partition layout and application digest. A current private NVS
snapshot or an independently verified credential reprovisioning path is
required. Normal recovery firmware writes only documented bootloader,
partition, OTA and application offsets and preserves NVS. A merged factory
image at offset zero is a separate destructive path and is excluded from the
ordinary installer. The gen4 capture records its exact 28CT model and
read-only application image; its recovery profile has no actuator command.

The manifest's function dependency graph is explicit: `Freeze Protect` needs
the Pi Hub, paired-output daemon, Node-RED and gateway; `Light` needs its Pi
controller/driver and camera integration; `Roon` needs the Docker Bridge and
the Dial. The Gen4 display is optional and read-only. A later installer must
resolve shared Pi prerequisites once and reject a selection with missing
artifacts or credentials rather than guessing a substitute release.

## State model and acceptance

Each component advances independently through `inventoried`, `captured`,
`sealed`, `cloud_verified` and `restore_tested`. `recoverable` is a displayed
conclusion only for a `restore_tested` component with matching receipts for
the same bundle ID. The system is fully recoverable only if every selected
component and required dependency has that grade. A missing spare device or
inaccessible host leaves `prepared_not_tested` with the gap shown plainly.

A restore drill starts by downloading the OneDrive bundle to a different
Windows machine, verifying the signature and all hashes, and decrypting the
private archive locally. Docker data is restored into an isolated test
environment. Pi and ESP procedures use matching spare hardware when
available, with valve and lamp loads disconnected. Preflight checks exact
device identity and target baseline; every write is followed by independent
readback and a redacted receipt. Software requests for `DRAIN`/`OFF` and GPIO
readbacks do not prove valve position, relay contact state or lamp behavior.
No drill sends `SUPPLY`, starts a shower, turns on the light or starts Roon
playback automatically.

An interrupted or failed capture retains its staging directory and redacted
failure receipt. It never overwrites the last verified bundle. A failed
restore stops at the component boundary, leaves requested outputs at
`DRAIN`/`OFF` where software can do so, and does not retry or roll back a
safety-related write automatically. The operator reviews the exact receipt
before another attempt. No status is upgraded by a test from a different
bundle ID or hardware identity.

## Verification plan and delivery order

The bundle implementation will have synthetic fixtures for Pi, Docker and
both ESP targets. Tests cover manifest schema and dependency resolution,
missing/mismatched artifacts, tampering, bad signatures, wrong passphrase,
interrupted OneDrive copy, unclassified secret-bearing artifacts, mismatched
hardware, and receipt/state transitions. No test fixture contains production
credentials. Python changes run the repository's full Pytest and Ruff checks;
commissioning-asset changes additionally run the focused integration test and
shell syntax checks required by `AGENTS.md`.

Delivery proceeds in two reviewed subprojects:

1. Implement this bundle format, local capture/verification tools and a
   restore-drill runbook. First establish fresh live inventories; if access
   is unavailable, produce a partial bundle with explicit unknowns.
2. Specify and build the guided Windows installer against the frozen bundle
   schema. Its first release can prepare target-specific packages and local
   console instructions; live deployment and physical acceptance remain
   separately authorized operations.

The first subproject is complete only when a bundle can be downloaded from
OneDrive, verified on another Windows machine, decrypted with the separate
passphrase, and the tested components have matching restore receipts. A
repository test pass or a completed OneDrive upload alone is not completion.
