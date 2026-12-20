# Recovery Bundle Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Windows-run bundle builder and independent verifier that preserve exact, classified artifacts and never claim a component recoverable without matching restore evidence.

**Architecture:** A small Python package accepts operator-staged artifacts; it has no Pi, Synology or serial transport. It validates a versioned manifest, encrypts private files with the pinned age CLI, signs the sealed manifest with Ed25519, and verifies an independently downloaded OneDrive copy. Append-only signed receipts track cloud and restore evidence without rewriting the sealed core. Device-specific capture providers are separate follow-on plans.

**Tech Stack:** Python >=3.12, Pytest, Ruff, optional `cryptography==48.0.1` for Ed25519, official age CLI v1.3.2 for passphrase encryption, Windows PowerShell for the operator runbook.

**Spec:** `docs/superpowers/specs/2026-10-20-system-recovery-bundle-design.md`

## Global Constraints

- The first implementation is offline and read-only with respect to Pi, Synology, Dial and Gen4; no SSH, GPIO, Docker or serial writes.
- Bundle layout is `manifest.json`, `manifest.sig`, `public/`, `private.age`, and `receipts/`; a new capture always creates a new bundle ID.
- A passphrase or signing private key is never accepted on a command line, placed in OneDrive, logged, committed or put in the manifest.
- Files that may contain credentials must be explicitly classified private; unknown classification fails closed. Plaintext private names and hashes are not written to the public manifest.
- `uploaded` requires an operator receipt that the OneDrive sync client completed; `cloud_verified` requires independent download and verification on another Windows machine.
- `recoverable` requires a matching signed restore receipt for the exact bundle ID, component and device identity; repository tests and an upload alone do not qualify.
- No step sends SUPPLY, starts a shower, turns on a light, changes Roon playback or changes the restricted Pi SSH boundary.

## Review Focus

1. A manifest path containing `..`, an absolute prefix or a Windows alternate-data-stream colon must be rejected before reading any file (Task 1).
2. A symlink or junction introduced after staging must be rejected before hashing or sealing (Task 1 and Task 2).
3. A source artifact changed between inventory and seal must stop sealing rather than sign the new bytes silently (Task 2).
4. A partial OneDrive sync or a same-machine local reread must not produce `cloud_verified` (Task 4).
5. A validly signed receipt for a different bundle, component or device must not upgrade status (Task 3).

---

### Task 1: Manifest contract and safe paths

**Files:**
- Create: `src/freeze_protect/recovery/__init__.py`
- Create: `src/freeze_protect/recovery/manifest.py`
- Test: `tests/unit/test_recovery_manifest.py`

**Interfaces:**
- Produces: `parse_draft(raw: bytes) -> BundleDraft`, `parse_manifest(raw: bytes) -> Manifest`, `validate_selection(manifest: Manifest) -> None`, and `resolve_member(root: Path, name: str) -> Path`.
- `BundleDraft` names classified source files and their capture hashes. Kinds `nvs`, `full_flash`, `environment`, `database`, `token`, and `bridge_data` are private-only; a Docker image is private unless its build provenance proves that it contains no credentials. `Manifest` exposes `bundle_id`, `schema_version=1`, `components`, public artifact `path/size/sha256`, encrypted `private_archive` `size/sha256`, and `created_at`. Plaintext private paths and hashes live only in an index inside the encrypted archive.
- Component IDs are `pi_freeze`, `pi_light`, `roon_bridge`, `waveshare_dial`, and `gen4_28ct`. Function profiles require `pi_freeze` for Freeze Protect, `pi_light` for Light, and `roon_bridge` plus `waveshare_dial` for Roon; Gen4 is optional. Required artifact kinds are declared per component (Pi Hub/paired daemon/Node-RED/gateway, light controller/driver/camera integration, Bridge image/Compose/data, Dial app/private NVS, Gen4 app), so selection validation rejects a partial package.

- [ ] **Step 1: Write failing table-driven tests** for valid drafts/manifests, schema rejection, selected function missing one required component or artifact kind, duplicate case-insensitive paths, no plaintext private metadata in a sealed manifest, and unsafe paths (absolute POSIX/Windows, traversal, ADS, symlink/junction).

  ```python
  def test_traversal_is_rejected_before_read(tmp_path):
      with pytest.raises(ValueError):
          resolve_member(tmp_path, "../private.age")
  ```

- [ ] **Step 2: Run** `python -m pytest -q tests/unit/test_recovery_manifest.py`; expect new tests to fail because the module is absent.
- [ ] **Step 3: Implement `resolve_member(root: Path, name: str) -> Path`**; accept only forward-slash relative paths that resolve below the root without links.
- [ ] **Step 4: Implement `parse_draft(raw: bytes) -> BundleDraft` and `parse_manifest(raw: bytes) -> Manifest`** with canonical UTF-8 JSON, sorted keys and no insignificant whitespace.
- [ ] **Step 5: Implement `validate_selection(manifest: Manifest) -> None`** using the fixed function and artifact-kind profiles above.
- [ ] **Step 6: Run** the focused test; expect pass, then `python -m ruff check src/freeze_protect/recovery tests/unit/test_recovery_manifest.py`; expect pass.
- [ ] **Step 7: Commit** only these files with `feat(recovery): define bundle manifest and safe paths`.

### Task 2: Local sealing, encryption and signature

**Files:**
- Create: `src/freeze_protect/recovery/seal.py`
- Create: `src/freeze_protect/recovery/crypto.py`
- Modify: `pyproject.toml` (add optional `recovery` extra and `recovery-bundle` console script)
- Test: `tests/unit/test_recovery_seal.py`
- Test: `tests/integration/test_recovery_crypto.py`

**Interfaces:**
- Consumes: Task 1 `BundleDraft` and `resolve_member`.
- Produces: `seal_bundle(staging: Path, destination: Path, draft: BundleDraft, age_exe: Path, signing_key: Path) -> Path`; `verify_signature(manifest_bytes: bytes, signature: bytes, trusted_key: bytes) -> None`; `encrypt_private(source_dir: Path, output: Path, age_exe: Path) -> None`; `verify_private(archive: Path, age_exe: Path) -> None`.
- The signed payload is the exact bytes of `manifest.json`. A trusted Ed25519 public key is supplied from outside the bundle; `manifest.sig` contains only the raw 64-byte signature.

- [ ] **Step 1: Write failing tests** showing that unclassified or known secret-bearing public kinds, missing files, symlink swaps, stale capture hashes and an existing destination all stop before a signed bundle appears. Add a real age round-trip integration test with fixture-only secrets and wrong-passphrase rejection; skip only when the pinned age binary is unavailable and keep a separate CI job that installs and runs it.

  ```python
  def test_changed_source_does_not_seal(staged_draft, signing_key, age_exe):
      staged_draft.source.write_bytes(b"changed after capture")
      with pytest.raises(ValueError):
          seal_bundle(staged_draft.root, staged_draft.output, staged_draft.draft, age_exe, signing_key)
      assert not staged_draft.output.exists()
  ```

- [ ] **Step 2: Run** `python -m pytest -q tests/unit/test_recovery_seal.py tests/integration/test_recovery_crypto.py`; expect failure for missing interfaces.
- [ ] **Step 3: Implement `encrypt_private(source_dir: Path, output: Path, age_exe: Path) -> None`**; build a tar with private member index, require age v1.3.2 and invoke `age -p` on an interactive terminal without passphrase arguments, environment or pipe.
- [ ] **Step 4: Implement `verify_private(archive: Path, age_exe: Path) -> None`**; decrypt to private temporary storage, check safe tar member paths and hashes, then remove this working copy.
- [ ] **Step 5: Implement `verify_signature(manifest_bytes: bytes, signature: bytes, trusted_key: bytes) -> None`** using Ed25519.
- [ ] **Step 6: Implement `seal_bundle(staging: Path, destination: Path, draft: BundleDraft, age_exe: Path, signing_key: Path) -> Path`**; rehash source bytes immediately before copy, create exclusive temporary output, sign after final hashes, atomically rename and remove only this attempt's temporary output on failure.
- [ ] **Step 7: Run** focused tests and Ruff; expect pass. Manually inspect process arguments during fixture encryption; expect no passphrase.
- [ ] **Step 8: Commit** with `feat(recovery): seal and sign local bundles`.

### Task 3: Independent verification and receipt grades

**Files:**
- Create: `src/freeze_protect/recovery/verify.py`
- Create: `src/freeze_protect/recovery/receipts.py`
- Test: `tests/unit/test_recovery_verify.py`
- Test: `tests/unit/test_recovery_receipts.py`

**Interfaces:**
- Consumes: Task 1 manifest parser and Task 2 signature verifier.
- Produces: `verify_bundle(root: Path, trusted_key: bytes) -> VerifiedBundle`; `append_receipt(root: Path, receipt: Receipt, signing_key: Path) -> Path`; `import_receipt(root: Path, signed_receipt: Path, trusted_key: bytes) -> Path`; `grade_component(bundle: VerifiedBundle, receipts: Sequence[VerifiedReceipt], component_id: str, device_id: str) -> str`. `VerifiedReceipt` is constructed only after checking the receipt signature with the enrolled trust key.
- Receipt files are append-only, individually Ed25519-signed, named by random ID and contain bundle ID, component ID, device ID, phase, timestamp, result and redacted evidence hash. They cannot alter the signed core. The accepted phases are `uploaded`, `cloud_verified`, and `restore_tested`; only `restore_tested` with result `passed` can yield `recoverable`.

- [ ] **Step 1: Write failing tests** for changed manifest, changed public artifact, changed `private.age`, missing trusted key, unsigned receipt, duplicate receipt ID, importing a foreign receipt, wrong bundle/component/device, and passed receipt without a preceding independent cloud receipt.

  ```python
  def test_foreign_receipt_cannot_mark_device_recoverable(verified_bundle, foreign_receipt):
      assert grade_component(verified_bundle, [foreign_receipt], "pi_freeze", "pi-a") != "recoverable"
  ```

- [ ] **Step 2: Run** `python -m pytest -q tests/unit/test_recovery_verify.py tests/unit/test_recovery_receipts.py`; expect failure.
- [ ] **Step 3: Implement `verify_bundle(root: Path, trusted_key: bytes) -> VerifiedBundle`**; verify signature before trusting manifest paths and stream file hashes without reading secrets into diagnostic output.
- [ ] **Step 4: Implement `append_receipt(root: Path, receipt: Receipt, signing_key: Path) -> Path`** as a create-new signed file; reject duplicate IDs.
- [ ] **Step 5: Implement `import_receipt(root: Path, signed_receipt: Path, trusted_key: bytes) -> Path`**; verify signature and bundle ID before create-new import.
- [ ] **Step 6: Implement `grade_component(bundle: VerifiedBundle, receipts: Sequence[VerifiedReceipt], component_id: str, device_id: str) -> str`**; use only matching, monotonic evidence phases.
- [ ] **Step 7: Run** focused tests and Ruff; expect pass.
- [ ] **Step 8: Commit** with `feat(recovery): verify bundles and signed receipts`.

### Task 4: OneDrive handoff and second-machine check

**Files:**
- Create: `src/freeze_protect/recovery/cloud.py`
- Test: `tests/unit/test_recovery_cloud.py`

**Interfaces:**
- Consumes: Task 3 `verify_bundle` and `append_receipt`.
- Produces: `copy_to_onedrive(bundle: VerifiedBundle, onedrive_root: Path) -> Path` and `verify_download(downloaded_root: Path, trusted_key: bytes, origin_machine_id: str, signing_key: Path) -> Path`. The latter writes a signed receipt for later import into the original bundle.
- The first call copies into a new bundle-ID directory without overwrite and returns `copy_pending`; it does not infer sync completion. The second call rejects a path inside the configured originating OneDrive directory or a matching machine ID and returns a `cloud_verified` receipt only after complete signature/hash verification. The machine ID is an operator evidence field, not cryptographic proof of a different host.

- [ ] **Step 1: Write failing tests** for duplicate destination, partial copy, changed downloaded byte, local OneDrive placeholder path and same-machine verification; assert that none creates a cloud-verified receipt.

  ```python
  def test_same_machine_copy_is_not_cloud_verified(local_copy, trusted_key, signing_key, monkeypatch):
      monkeypatch.setattr(cloud.platform, "node", lambda: "same-host")
      with pytest.raises(ValueError):
          verify_download(local_copy, trusted_key, origin_machine_id="same-host", signing_key=signing_key)
      assert not list((local_copy / "receipts").iterdir())
  ```

- [ ] **Step 2: Run** `python -m pytest -q tests/unit/test_recovery_cloud.py`; expect failure.
- [ ] **Step 3: Implement `copy_to_onedrive(bundle: VerifiedBundle, onedrive_root: Path) -> Path`** with a new temporary directory, copy-plus-fsync where available, final rename and cleanup limited to this attempt; return `copy_pending`.
- [ ] **Step 4: Implement `verify_download(downloaded_root: Path, trusted_key: bytes, origin_machine_id: str, signing_key: Path) -> Path`**; reject same-machine evidence and write a signed receipt only after full bundle verification.
- [ ] **Step 5: Run** focused tests and Ruff; expect pass. Confirm that operator sync confirmation is a separate signed `uploaded` receipt through Task 3.
- [ ] **Step 6: Commit** with `feat(recovery): hand off bundles to OneDrive`.

### Task 5: Windows CLI and synthetic restore drill

**Files:**
- Create: `src/freeze_protect/recovery/cli.py`
- Create: `deployment/recovery-bundle/README.md`
- Create: `deployment/recovery-bundle/example-manifest.json` (fake identities only)
- Test: `tests/integration/test_recovery_cli.py`
- Modify: `tests/unit/test_documentation_links.py` only if the new local links require it

**Interfaces:**
- Consumes: Tasks 1–4. CLI verbs: `init-trust`, `seal`, `verify`, `verify-private`, `copy-onedrive`, `record-uploaded`, `verify-download`, `import-receipt`, `record-restore`, and `status`.
- `seal` reads a prepared manifest and staged files; `record-restore` accepts a reviewed redacted receipt for the exact device and never runs restore commands. Every verb prints only bundle ID, safe status, hashes and receipt paths.

- [ ] **Step 1: Write a failing integration test** that seals fixture artifacts, verifies a copy under a different simulated machine ID, records a signed restore receipt, and observes only the tested component become `recoverable`. Assert no token-shaped fixture value appears in stdout, stderr, manifest or receipts.

  ```python
  def test_fixture_drill_is_component_specific(result, capsys):
      assert result.grades["pi_freeze"] == "recoverable"
      assert result.grades["roon_bridge"] == "prepared_not_tested"
      assert "fixture-token" not in capsys.readouterr().out
  ```

- [ ] **Step 2: Run** `python -m pytest -q tests/integration/test_recovery_cli.py`; expect failure.
- [ ] **Step 3: Implement `init-trust`**; create a passphrase-encrypted Ed25519 private key only at an explicit operator-supplied path outside OneDrive, print the public fingerprint and enroll the public key outside the bundle.
- [ ] **Step 4: Implement the remaining CLI verbs** by calling Tasks 1–4; `verify` accepts only the enrolled trust key, and `record-restore` signs a reviewed receipt without running restore commands.
- [ ] **Step 5: Write the operator guide** covering age v1.3.2 from the [official release](https://github.com/FiloSottile/age/releases/tag/v1.3.2), passphrase/key storage outside OneDrive, sync confirmation, independent second-Windows download, receipt import and exact status meanings. State that live Pi/Docker/ESP capture and restore follow later.
- [ ] **Step 6: Run** the focused integration test, then `python -m pytest -q` and `python -m ruff check .`; expect all pass. Run `python -m pytest -q tests/integration/test_workstation_commissioning_assets.py` if commissioning assets changed, and `sh -n` for any changed shell script.
- [ ] **Step 7: Commit** with `feat(recovery): expose Windows bundle workflow`.

## Follow-on plans and handoff

This plan does not capture live Pi, Docker or ESP state and does not mark the present installation recoverable. After it passes, write separate plans for (1) Pi capture at the trusted console, (2) Synology image/data capture, and (3) identity-bound Dial/Gen4 capture and disconnected-load restore drills. Each consumes this bundle contract and obtains its own hardware-specific evidence. The guided installer is the second subproject in the approved spec and receives its own spec and plan.
