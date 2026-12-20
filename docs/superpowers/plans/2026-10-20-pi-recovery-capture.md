# Pi Recovery Capture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Capture the installed Freeze Protect and Light Pi state at a trusted local console, carry its private bytes on an encrypted USB disk, and import it into a verifiable Windows recovery bundle without touching live controls.

**Architecture:** Add a versioned v2 manifest contract while keeping the v1 parser and installer behavior intact. A fixed-source Pi collector produces an encrypted, independently checkable capsule; a Windows importer verifies it, stages exact artifacts for the existing sealer, and marks Light incomplete until a separate camera-VM capture is present. The VM exporter and physical restore are separate projects.

**Tech Stack:** Python 3.12 standard library, SQLite online backup, existing `age` v1.3.2 and Ed25519 recovery tools, pytest, Ruff; Linux local console for capture and Windows terminal for import.

**Spec:** `docs/superpowers/specs/2026-10-20-pi-recovery-capture-design.md`

## Global Constraints

- Review `deployment/WORKSTATION_CODEX_COMMISSIONING.md`, `deployment/workstation-codex/CODEX_COMMISSIONING_PROMPT.md` and `docs/PROJECT_STATE.md` before any live commissioning or deployment; repository, Pi and physical evidence stay distinct.
- Keep the 24 V valve and lamp supplies disconnected for a later local-console capture; preserve DRAIN/OFF, GPIO 26/20 pairing, and never issue GPIO, relay, service, playback, `SUPPLY` or shower writes from the collector.
- Do not extend the restricted `freezeprotect-commission` SSH allowlist. The exporter is a reviewed, local-console operation; no arbitrary remote backup command is introduced.
- Use a fixed installed-source allowlist, no recursive `/opt` or home-directory sweep; reject links, unknown file types, missing files, changed metadata and unstable SQLite/sentinel/flow snapshots.
- Keep private values, source paths and filenames out of normal logs, Git, OneDrive and shell arguments. Encrypt private bytes on the Pi with a pinned, locally verified `age` v1.3.2 before copying them to the owner-selected external USB disk.
- The owner selected personal OneDrive. Verify the sync root at runtime; do not hardcode this machine's current path or call `copy_pending` an upload receipt.
- V1 bundles remain readable with exactly their old semantics. V2 signed metadata binds required private kinds to components; individual secret filenames live only inside the encrypted archive.
- Pi-only capture can seal a complete `freeze` selection but cannot offer `light` as complete or restore-ready without `camera_adapter_vm`. An incomplete Pi Light observation stays separate from a complete Light function claim.
- No live Pi capture, real USB copy, OneDrive upload or restore drill is part of code implementation or synthetic acceptance. Device actions require their own reviewed procedure and evidence.
- Python changes require `python -m pytest -q` and `python -m ruff check .`; changed console scripts also require `sh -n` and the focused commissioning-assets integration test. Report baseline failures distinctly.

## File Structure

| File | Responsibility |
| --- | --- |
| `src/freeze_protect/recovery/manifest.py` | V1/V2 model, exact per-version component dependencies, signed private-kind bindings and strict parsing. |
| `src/freeze_protect/recovery/crypto.py`, `seal.py`, `verify.py`, `install_plan.py`, `install_package.py` | Put component/kind bindings inside the encrypted v2 index, compare them to the signed manifest, resolve versioned dependencies and refuse incomplete selections. |
| `src/freeze_protect/recovery/pi_sources.py` | Fixed Pi source descriptors and read-only identity/service inventory; no device writes. |
| `src/freeze_protect/recovery/pi_snapshot.py` | Stable regular-file copies and consistent SQLite/sentinel pair snapshots. |
| `src/freeze_protect/recovery/pi_capsule.py` | Local Pi staging, classification, `age` encryption, redacted capsule index and atomic USB publication. |
| `src/freeze_protect/recovery/pi_import.py` | Windows capsule validation, private decryption into restricted local staging and preparation for the existing sealer. |
| `src/freeze_protect/recovery/pi_cli.py`, `src/freeze_protect/recovery/cloud.py`, `deployment/pi-recovery-capture/README.md` | Explicit local-console export, Windows import and verified personal OneDrive destination; required physical/evidence checkpoints. |
| `tests/unit/test_recovery_v2_manifest.py`, `tests/unit/test_recovery_pi_*.py`, `tests/integration/test_recovery_pi_cli.py` | Synthetic contract, race, privacy, transfer and CLI tests; no real device access. |

## Review Focus

1. A v1 bundle with a valid old Light selection must still verify unchanged; Task 1 pins compatibility before adding v2 requirements.
2. A source replaced by a symlink or changed between stat and copy must abort without following or accepting the replacement; Task 2 tests this race.
3. A valid SQLite backup paired with a changed weather-identity sentinel must abort the whole capture; Task 3 tests this cross-file race.
4. A USB disk that disappears during copy must leave no published capsule or success status; Task 4 tests interrupted publication.
5. A private payload with an extra, unbound kind must be rejected on Windows even when its encrypted index hashes pass; Task 5 tests strict binding.

---

### Task 1: Versioned bundle contract and installer dependency resolution

**Files:** Modify `src/freeze_protect/recovery/manifest.py`, `crypto.py`, `seal.py`, `verify.py`, `install_plan.py`, `install_package.py`, `install_runbook.py`; create `tests/unit/test_recovery_v2_manifest.py`; extend existing manifest/seal/installer fixtures where needed.

**Interfaces:** Keep `parse_draft(raw: bytes) -> BundleDraft`, `parse_manifest(raw: bytes) -> Manifest` and `validate_selection(manifest: Manifest) -> None`. Add `Component.required_private_kinds: tuple[str, ...] = ()` and `required_components(version: int, function: str) -> frozenset[str]`. V2 `light` depends on `pi_light` and `camera_adapter_vm`; v1 uses the existing constants. Add v2-only `camera_adapter_vm` to the component-kind map and explicit private kind names for Hub DB/sentinel, Node-RED state, Light environment/DB/role tokens and adapter state. Signed v2 manifests carry required private-kind bindings, and the encrypted v2 index carries each private member's component/kind; `verify_private` returns those bindings for comparison by the installer without exposing names. V1 canonical fields and encrypted-index semantics remain unchanged.

- [ ] **Step 1: Write failing tests** `test_v1_signed_bundle_and_installer_still_verify`, `test_v2_requires_bound_private_kinds`, `test_v2_rejects_missing_camera_vm_for_light`, `test_v2_freeze_with_observed_pi_light_still_seals`, `test_v2_rejects_unknown_or_duplicate_private_binding`, `test_v2_signed_binding_disagrees_with_encrypted_index`, and `test_installer_uses_v2_dependencies`. Assert the v1 fixture is byte-for-byte readable and a Pi-only v2 manifest can list `freeze` but not `light`.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/unit/test_recovery_v2_manifest.py`; expect failures on absent v2 support.
- [ ] **Step 3: Implement** the versioned contract, `required_components`, parser/serializer changes and manifest-aware installer selection. Keep v1 parsing and canonical serialization paths separate from v2 so old signatures remain valid. Make sealing bind each v2 private artifact to its component/kind in the encrypted index, and make private verification/installer compare the decrypted inventory to signed required bindings; a nonempty archive alone is insufficient.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/unit/test_recovery_v2_manifest.py tests/unit/test_recovery_manifest.py tests/unit/test_recovery_seal.py tests/unit/test_recovery_verify.py tests/unit/test_recovery_install_plan.py tests/unit/test_recovery_install_package.py`; expect pass. Run `python -m ruff check src/freeze_protect/recovery tests/unit/test_recovery_v2_manifest.py`.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery tests/unit/test_recovery_v2_manifest.py tests/unit/recovery_helpers.py && git commit -m "feat(recovery): add versioned Pi capture contract"` (include only changed existing tests).

### Task 2: Fixed-source Pi inventory and stable file copy

**Files:** Create `src/freeze_protect/recovery/pi_sources.py`, `tests/unit/test_recovery_pi_sources.py`.

**Interfaces:** Produce `PiSource(component_id: str, kind: str, source: Path, classification: str, required: bool)` and `inventory_pi(root: Path, *, source_map: tuple[PiSource, ...]) -> PiInventory`. `PiInventory` contains model/OS/kernel, observed service ownership/revisions, and file records with size/SHA-256/owner/mode; redacted serialization excludes private path and value fields. The built-in source map explicitly covers `/etc/rpi-freeze-protect/environment`, `/etc/rpi-freeze-protect/node-red.env`, `/var/lib/rpi-freeze-protect/freeze-protect.db` and its `.weather-identity` peer, `/mnt/dietpi_userdata/node-red/flows.json` and active settings/credentials, `/etc/independent-light/{controller,executor}.env`, `/var/lib/independent-light/independent-light.db`, named installed systemd units, and fixed installed code/config paths confirmed from the units. Each unit path and additional gateway path needs an enumerated entry, never a directory sweep; an unexpected installed path stops capture pending map review. Test injection uses a fixture root but production refuses arbitrary user-supplied paths.

- [ ] **Step 1: Write failing tests** `test_inventory_only_reads_reviewed_sources`, `test_missing_or_unexpected_file_fails`, `test_link_or_source_swap_fails`, `test_private_path_and_value_absent_from_redacted_inventory`, and `test_unknown_model_or_service_owner_fails`. Fixtures emulate the Pi file tree; tests assert no GPIO/service calls.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/unit/test_recovery_pi_sources.py`; expect missing module/functions.
- [ ] **Step 3: Implement** `inventory_pi` and `copy_stable_regular(source: Path, target: Path) -> FileRecord` with descriptor-based regular-file checks, metadata/hash checks before and after copy, and no symlink traversal. Reject unknown required identity or service state; do not infer installed bytes from Git.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/unit/test_recovery_pi_sources.py`; expect pass, then Ruff on changed files.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/pi_sources.py tests/unit/test_recovery_pi_sources.py && git commit -m "feat(recovery): inventory fixed Pi sources"`.

### Task 3: Coherent live-data snapshots

**Files:** Create `src/freeze_protect/recovery/pi_snapshot.py`, `tests/unit/test_recovery_pi_snapshot.py`.

**Interfaces:** Produce `snapshot_sqlite(source: Path, destination: Path) -> FileRecord` and `snapshot_weather_pair(database: Path, sentinel: Path, destination: Path) -> tuple[FileRecord, FileRecord]`. Use SQLite's backup API and `PRAGMA integrity_check`; check source identity/journal state and sentinel before/after. Use Task 2's `copy_stable_regular` for Node-RED flows/settings and unit/config files.

- [ ] **Step 1: Write failing tests** `test_online_backup_is_integral`, `test_source_writes_or_unsupported_journal_stop`, `test_changed_weather_sentinel_aborts_pair`, `test_changed_node_red_flow_aborts`, and `test_no_service_or_gpio_mutation`. Assert no snapshot is marked complete after a consistency failure.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/unit/test_recovery_pi_snapshot.py`; expect missing module/functions.
- [ ] **Step 3: Implement** the two named snapshot functions. Use read-only SQLite source access where supported; abort rather than switch journal mode, stop services or accept a changing source. Keep local scratch root-only and clean up failed snapshots best-effort.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/unit/test_recovery_pi_snapshot.py tests/unit/test_recovery_pi_sources.py`; expect pass, then Ruff on changed files.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/pi_snapshot.py tests/unit/test_recovery_pi_snapshot.py && git commit -m "feat(recovery): snapshot stable Pi data"`.

### Task 4: Encrypted Pi capsule and USB handoff

**Files:** Create `src/freeze_protect/recovery/pi_capsule.py`, `tests/unit/test_recovery_pi_capsule.py`.

**Interfaces:** Consume `PiInventory`, `PiSource`, `copy_stable_regular`, the Task 3 snapshot functions and existing `encrypt_private`. Produce `capture_pi(source_root: Path, scratch: Path, usb_target: Path, age_exe: Path) -> Path`. The output is a new capsule directory with a canonical public index, hashed public artifacts and encrypted private archive; its status is `captured_local`, not `recoverable`. Production accepts only `/` as `source_root`; fixture roots are test-only injection.

- [ ] **Step 1: Write failing tests** `test_capsule_has_only_public_bytes_and_redacted_index`, `test_age_version_or_encryption_failure_aborts`, `test_interrupted_usb_copy_leaves_no_published_capsule`, `test_existing_target_not_overwritten`, `test_private_staging_permissions_and_cleanup`, and `test_pi_only_light_remains_incomplete`. Use a fake age executable for failure paths and fixture data with canary credentials.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/unit/test_recovery_pi_capsule.py`; expect missing module/function.
- [ ] **Step 3: Implement** `capture_pi` with new root-only staging, fixed source map, snapshot classification, SHA-256 checks, `age` v1.3.2 verification, encrypted private archive, atomic sibling-directory publish to USB and redacted error categories. Never overwrite a prior capsule or report success on a partial copy.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/unit/test_recovery_pi_capsule.py tests/unit/test_recovery_pi_snapshot.py`; expect pass, then Ruff on changed files.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/pi_capsule.py tests/unit/test_recovery_pi_capsule.py && git commit -m "feat(recovery): export encrypted Pi capsule"`.

### Task 5: Windows capsule verification and bundle import

**Files:** Create `src/freeze_protect/recovery/pi_import.py`, `tests/unit/test_recovery_pi_import.py`; adapt `src/freeze_protect/recovery/crypto.py` only if a verified extraction helper is necessary.

**Interfaces:** Produce `verify_pi_capsule(capsule: Path, age_exe: Path) -> VerifiedPiCapsule` and `stage_pi_bundle(capsule: VerifiedPiCapsule, destination: Path, age_exe: Path) -> Path`. Verify the encrypted index and each classified member before staging; create a v2 draft plus exact public/private files suitable for `seal_bundle`. `stage_pi_bundle` never signs, copies to OneDrive or marks Light complete; caller supplies an existing encrypted Windows volume outside the sync root.

- [ ] **Step 1: Write failing tests** `test_import_rejects_tampered_public_or_private_member`, `test_extra_unbound_private_kind_rejected`, `test_wrong_passphrase_leaves_no_stage`, `test_link_or_path_traversal_rejected`, `test_no_plaintext_or_secret_path_in_status`, and `test_v2_draft_offers_freeze_only_until_vm_present`. Assert staging data validates through `parse_draft` and `seal_bundle` on synthetic fixtures.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/unit/test_recovery_pi_import.py`; expect missing module/functions.
- [ ] **Step 3: Implement** the two named interfaces with strict capsule/member allowlists, cryptographic and hash checks, age decryption only into a restricted local temporary directory, and atomic staging. Keep untrusted archive paths out of error output and never trust unencrypted index claims alone.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/unit/test_recovery_pi_import.py tests/unit/test_recovery_v2_manifest.py tests/unit/test_recovery_seal.py`; expect pass, then Ruff on changed files.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/pi_import.py src/freeze_protect/recovery/crypto.py tests/unit/test_recovery_pi_import.py && git commit -m "feat(recovery): import verified Pi capsule"` (omit unchanged files).

### Task 6: Operator commands and evidence guide

**Files:** Create `src/freeze_protect/recovery/pi_cli.py`, `tests/integration/test_recovery_pi_cli.py`, `deployment/pi-recovery-capture/README.md`; modify `src/freeze_protect/recovery/cloud.py`, `src/freeze_protect/recovery/cli.py`, `tests/unit/test_recovery_cloud.py`, `pyproject.toml` for a `recovery-pi` console script and update `deployment/recovery-bundle/README.md` with the v2 import handoff.

**Interfaces:** Produce `main(argv: list[str] | None = None) -> int` with explicit `export` (Pi local console) and `import` (Windows local capsule-to-staging) verbs. `export` requires a fresh operator confirmation of disconnected valve/lamp loads and an external USB destination; `import` requires explicit encrypted scratch and age path. Add `resolve_personal_onedrive_root(candidate: Path) -> Path` in `cloud.py` and require the existing `recovery-bundle copy-onedrive` verb to verify an operator-supplied personal root rather than infer from a hardcoded path or accept a business root. A separate existing `recovery-bundle seal` step signs the staged draft; neither Pi verb contacts devices remotely or uploads to OneDrive.

- [ ] **Step 1: Write failing tests** `test_export_refuses_missing_disconnected_load_confirmation`, `test_import_reports_incomplete_light`, `test_cli_redacts_private_paths_and_credentials`, `test_no_remote_or_actuator_api_called`, `test_personal_onedrive_root_rejects_business_or_linked_root`, and `test_help_shows_local_console_and_windows_boundaries`. Add documentation link checks.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/integration/test_recovery_pi_cli.py`; expect missing CLI/entry point.
- [ ] **Step 3: Implement** the CLI, personal-root validation and guide. Resolve and inspect the chosen sync root at runtime, fail closed when its identity is ambiguous, and never guess between personal and business accounts. Document local Pi identity/24 V/DRAIN/OFF checks, pinned age verification, USB transfer, Windows encrypted staging, subsequent seal/verify, personal OneDrive copy and second-machine verification, plus stop-on-failure and evidence status. Do not supply a remote export shortcut.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/integration/test_recovery_pi_cli.py tests/unit/test_recovery_pi_*.py tests/unit/test_recovery_v2_manifest.py tests/unit/test_documentation_links.py` (expand globs in PowerShell); expect pass. Run `python -m pytest -q`, `python -m ruff check .`, focused commissioning-assets test and `sh -n` on any changed shell script. Build/install a Windows wheel in a temporary environment and run `recovery-pi --help` and fixture-only import; report baseline failures separately.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/pi_cli.py src/freeze_protect/recovery/cloud.py src/freeze_protect/recovery/cli.py tests/integration/test_recovery_pi_cli.py tests/unit/test_recovery_cloud.py deployment/pi-recovery-capture/README.md deployment/recovery-bundle/README.md pyproject.toml && git commit -m "feat(recovery): guide local Pi capture and import"`.

## Final acceptance

- Review the branch against the approved spec with fresh context, fix Important/Critical findings with failing regression tests and rerun relevant checks.
- Record exact head SHA, test counts, baseline failures and a clean worktree. Confirm no real Pi, USB backup, OneDrive content, Docker host, Dial, Gen4 or electrical load was modified.
- Mark only synthetic/export-tool acceptance until a separately approved local Pi capture, second-machine download and disconnected-load restore drill have actual receipts. The camera-VM exporter remains a separate plan; Light stays incomplete before its capture.
