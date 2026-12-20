# Windows recovery installer design

## Purpose and status

This is the second subproject of the approved [system recovery design](2026-10-20-system-recovery-bundle-design.md). After a hardware loss, the owner starts on a Windows workstation, opens a previously sealed bundle, selects **Light**, **Freeze Protect**, **Roon**, and any included optional 4D Systems gen4-ESP32-28CT display, then receives a checked preparation package and device-specific local-console instructions. The first release prepares an offline recovery; it does not connect to, configure, flash, restart, or actuate a target. Live installation and physical acceptance require separate reviewed procedures and authority.

The current repository has the signed bundle schema and verifier, but no current complete installation capture or second-machine restore drill. No existing system or component is considered recoverable because this installer exists. The owner confirmed a guided Windows terminal menu for the first release, with equivalent explicit command-line arguments. A graphical wrapper may be added later without changing the planner contract.

## Options and decision

| Approach | Benefit | Cost and decision |
| --- | --- | --- |
| Offline manifest-driven preparation (selected) | Reuses the signed bundle and produces reproducible, inspectable output without target writes. | Operator still performs the later approved local-console restore. |
| Remote one-click deployment | Fewer manual steps after a disaster. | Requires new Pi, Docker and ESP write channels, credential handling, target identification and physical acceptance; excluded from the first release. |
| Static runbook only | Minimal software. | Cannot reliably reject a missing selected function, wrong bundle, altered artifact or incompatible target profile. |

## Inputs and trust boundary

The installer accepts a local downloaded bundle directory, an independently enrolled 32-byte Ed25519 public key, a new local output directory, selected functions, and operator-entered target descriptions. It calls the existing `verify_bundle` before interpreting any manifest field. It rejects an invalid signature, hash, schema, receipt, link/junction, extra member or missing artifact. It records the exact signed manifest SHA-256 in its plan. The public key must come from outside the bundle; it is never accepted from a bundle file.

Selections are a nonempty subset of `manifest.functions`. `FUNCTION_COMPONENTS` is the authoritative dependency map: Freeze Protect requires `pi_freeze`; Light requires `pi_light`; Roon requires both `roon_bridge` and `waveshare_dial`. The optional `gen4_28ct` can be selected only when present in the verified bundle and is labelled read-only. The planner includes each component once even when functions share a physical Pi. It does not infer a replacement device ID from the source `device_id`.

For each selected component, the operator enters the intended target model and a local target label. The model must exactly match the manifest's `hardware_model`; the label is descriptive, not proof of hardware identity. Labels use only ASCII letters, digits, `_`, `-` and `.`, begin with a letter or digit, and contain no whitespace or control characters. The output explicitly marks target identity `unverified` until a later local-console or readback procedure establishes it. An empty, conflicting or unrecognised target description blocks preparation. The source hardware identity, installed versions and receipt grades are presented as historical bundle evidence, not as observations of the replacement device.

If a selected component needs private material, the installer requires a successful interactive `verify_private` of the sealed `private.age` before preparing output. The age passphrase is entered only in age's terminal and is never passed as a command argument, environment value, log field or plan field. The installer does not extract private members or copy `private.age` to the preparation output; later approved restore procedures use the original verified bundle and their own private-data handling.

## Guided flow and output

1. Show bundle ID, creation time, signed manifest fingerprint, available functions and verified component grades. Distinguish `prepared_not_tested`, `uploaded`, `cloud_verified`, `recoverable` and `failed_evidence`; a low grade does not silently become a successful restore.
2. Let the owner choose functions and the optional gen4 display. Resolve required components and public/private artifact kinds from the verified manifest. Fail closed if any selected function or required artifact is absent.
3. Collect target descriptions and compare exact model strings. Show a review screen with selected functions, source identities, target labels, required private material and all unresolved evidence gaps.
4. Verify private archive integrity when required. Require the output to be outside the source bundle. Build a fresh output directory via local temporary staging, copy only selected public artifacts using safe relative paths, and re-hash every staged file against the signed manifest. Reverify the complete source bundle and receipt grades before publishing; abort if the manifest or grade inputs changed. Never overwrite an existing output.
5. Emit `plan.json`, a human-readable `README.md`, and `public/` files. `plan.json` is a versioned, non-secret preparation record with bundle ID, manifest SHA-256, a digest of the exact signed receipt set, selected functions/components, source and proposed target descriptors, copied artifact paths and hashes, private material *kinds* required, receipt grades, and `target_identity: unverified`. It contains no credential, absolute private path, decryption output, or executable remote command. The README gives reviewed per-component local-console checkpoints and clear stop conditions; it does not claim installation or physical acceptance.

The terminal menu and explicit non-interactive arguments call the same pure planner. Non-interactive mode must supply every choice explicitly and must not invent a default target. Both modes produce the same canonical `plan.json` for the same verified inputs. The command exits nonzero and leaves no published output on any verification or preparation failure. It never modifies the source bundle or its receipts.

## Component handoff boundaries

| Component | Preparation output | Later separately authorised operation |
| --- | --- | --- |
| `pi_freeze` | Exact public Hub, paired-daemon, Node-RED and gateway artifacts; private environment requirement; DRAIN and paired GPIO 26/20 checkpoint. | Restore at trusted local Pi console with 24 V valves disconnected, then independent service/readback/physical gates. No `SUPPLY` or shower command in the installer. |
| `pi_light` | Exact light controller, driver and camera integration artifacts; OFF checkpoint. | Restore at local Pi console with lamp load disconnected, followed by independent light-driver and physical checks. |
| `roon_bridge` | Compose artifact and private image/data requirements. | Restore Docker image and consistent `/data` snapshot on the chosen host; test in isolation before any production cutover. |
| `waveshare_dial` | Exact application artifact and private NVS/reprovisioning requirement. | Confirm ESP32-S3 identity and partition layout, then app-only write/readback if separately approved; never use a merged factory image by default. |
| `gen4_28ct` | Exact read-only display application artifact when selected. | Confirm gen4-ESP32-28CT identity and display behaviour; no actuator command. |

When Light and Freeze Protect share a Pi, the plan has one proposed Pi host and two component sections. This grouping is presentation only: it does not assert a common installed baseline or perform duplicate OS setup. A mismatch in declared target model or host grouping blocks preparation until the operator corrects the inputs or obtains a reviewed compatibility decision.

## Failure, safety and recovery

The first release opens no SSH session, serial port, Docker socket, HTTP actuator endpoint or GPIO device. It cannot send `SUPPLY`, light ON, Roon playback, valve or relay commands. The 24 V valve supply and lamp load remain disconnected for later bench procedures. Legal paired valve output combinations and physical position are outside this offline planner's observation; it preserves the documented GPIO 26/20 coupled invariant by generating no writes. A plan is not a deployment receipt and never raises a component's `recoverable` grade.

For invalid input, authentication failure, wrong passphrase, missing or changed file, model mismatch, failed re-hash, or interrupted copy, stop before publishing output. Remove only the installer's own temporary staging after verifying its resolved path; preserve the sealed bundle and any earlier package. Report a redacted, actionable error category. Do not automatically retry an ambiguous write in later restore procedures. Any future component writer must independently verify the plan and bundle, establish target identity and a pre-write backup, write once, read back, record a signed result, and stop at that component on a failed receipt.

For eventual live Freeze Protect commissioning, communication loss must leave local expiry/interlocks in authority; process crash/hang needs an independent enforcer; controller reset requires verified boot constraints; and loss/restoration of each controller, driver and 24 V supply needs observed safe behaviour. Response times and physical valve position remain unknown until measured. This installer implements none of those controls and cannot treat its offline checks as their evidence.

## Verification and acceptance

Pure planner tests use synthetic signed bundles for all three function combinations and optional display selection. They cover missing functions/artifacts, tampering, wrong trust key/passphrase, changed source during copy, unsafe paths and links, duplicate output, exact-model mismatch, source-versus-target identity, private-kind redaction, failure receipt precedence and deterministic plans. An integration test exercises the Windows CLI against a fixture bundle and confirms no private bytes, credentials or source mutation in output. The tests must assert that no network, serial, Docker or GPIO API is invoked.

Run the repository's full `python -m pytest -q` and `python -m ruff check .`; report any pre-existing failures by exact test name rather than claiming a green suite. A Windows installed-wheel smoke test verifies the command entry point and menu. A second-machine bundle download and a disconnected-load restore drill are separate acceptance records. The installer is accepted as **offline preparation** only when a verified fixture selection produces the correct public package and every rejection leaves no published output. It is never accepted as proof of restored hardware or a recoverable current installation.
