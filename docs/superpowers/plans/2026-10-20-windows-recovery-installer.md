# Windows Recovery Installer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Windows terminal installer that verifies a sealed recovery bundle and prepares a selected, public-only offline recovery package for Light, Freeze Protect, Roon and an optional read-only Gen4 display.

**Architecture:** Extend the existing `freeze_protect.recovery` package with a pure selection planner, a static handoff renderer, an atomic local packager and a thin terminal/explicit-argument CLI. The signed bundle remains the authority; output contains no private archive or device write path.

**Tech Stack:** Python 3.12, existing Ed25519/age bundle verifier, standard-library argparse/pathlib/shutil/json, pytest, Ruff, Windows installed-wheel smoke test.

**Spec:** `docs/superpowers/specs/2026-10-20-windows-recovery-installer-design.md`

## Global Constraints

- First release opens no SSH, serial, Docker, HTTP actuator or GPIO connection and performs no target write, restart, playback or actuation.
- The 24 V valve and lamp supplies remain disconnected for later tests; no `SUPPLY`, shower, or light ON path is generated.
- Selection is a nonempty subset of signed `manifest.functions`; `FUNCTION_COMPONENTS` and `PRIVATE_KINDS` in `manifest.py` define dependencies and private requirements. `gen4_28ct` is optional and read-only.
- Require exact target hardware-model strings but label replacement-device identity `unverified`; the source `device_id` is historical evidence, never a target ID.
- Require successful interactive `verify_private` for selected private kinds; never extract or publish `private.age`, its paths or passphrase.
- Publish only verified selected public artifacts, a canonical `plan.json` and a reviewed `README.md` to a new directory outside the source bundle. No output overwrite; no source or receipt mutation.
- Reverify the complete source bundle and grade inputs immediately before publication; stop on any change or failed receipt.
- Keep the distinction between repository tests, a prepared package, a second-machine download and physical restore acceptance.
- Python changes require `python -m pytest -q` and `python -m ruff check .`; report the seven pre-existing full-suite failures separately if they recur.

## File Structure

| File | Responsibility |
| --- | --- |
| `src/freeze_protect/recovery/install_plan.py` | Target validation, selection/dependency resolution, signed receipt grades and canonical plan document. No I/O except reading verified receipt files. |
| `src/freeze_protect/recovery/install_runbook.py` | Fixed, reviewed per-component offline/local-console checkpoints; no executable restore commands. |
| `src/freeze_protect/recovery/install_package.py` | Private verification, safe public copy, rehash, source/grade recheck and atomic output publication. |
| `src/freeze_protect/recovery/install_cli.py` | Windows terminal menu and equivalent explicit arguments; thin error boundary. |
| `pyproject.toml` | Add `recovery-installer` console entry point to the existing recovery extra. |
| `deployment/recovery-installer/README.md` | Operator use, evidence grades, limits and later human-supervised restore boundary. |
| `tests/unit/test_recovery_install_*.py`, `tests/integration/test_recovery_install_cli.py` | Synthetic signed-bundle, path, tamper, privacy and terminal tests. |

## Review Focus

1. A receipt appended after selection must prevent publication with a stale `recoverable` grade; Task 3 tests this race.
2. An output parent linked back into the source bundle must be rejected before copy; Task 3 tests this path alias.
3. Duplicate or extra keys in a target-description JSON must not silently replace a device choice; Task 4 tests strict parsing.
4. A shared Pi label for incompatible models or a Pi/non-Pi collision must not merge target sections; Task 1 tests both.
5. An untrusted error containing a fixture credential must not leak through normal CLI output; Task 4 tests redacted failure reporting.

---

### Task 1: Pure selection and target plan

**Files:** Create `src/freeze_protect/recovery/install_plan.py`, `tests/unit/test_recovery_install_plan.py`; extend `tests/unit/recovery_helpers.py` with a multi-component signed fixture while preserving its existing default.

**Interfaces:** Consumes `VerifiedBundle`, `FUNCTION_COMPONENTS`, `PRIVATE_KINDS`, `verify_receipt`, `grade_component`, and manifest `Component`/`Artifact`. Produces `TargetSpec(component_id: str, label: str, hardware_model: str)`, `InstallPlan` retaining `functions`, `targets` and `include_gen4` plus `to_document() -> dict[str, object]`, and `build_install_plan(bundle: VerifiedBundle, functions: tuple[str, ...], targets: dict[str, TargetSpec], *, include_gen4: bool = False) -> InstallPlan`. The document includes `receipt_set_sha256`, computed from sorted receipt filenames and raw SHA-256 hashes, including failed receipts.

- [ ] **Step 1: Write failing tests** `test_selects_exact_function_dependencies_and_optional_display`, `test_rejects_uncaptured_function_or_missing_target`, `test_rejects_wrong_model_and_target_label_collision`, `test_rejects_control_characters_in_target_label`, `test_plan_preserves_source_identity_but_marks_target_unverified`, and `test_failed_receipt_never_becomes_recoverable`. Assert deterministic selected-component order, selected public artifacts, private kind names only, manifest and receipt-set SHA-256, and real signed grades.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/unit/test_recovery_install_plan.py`; expected import failure for the new module, then behaviour-specific failures as the interface appears.
- [ ] **Step 3: Implement** the three named interfaces in `install_plan.py`. Reject duplicate/unknown functions and targets, require exact model strings and safe ASCII labels, allow a shared label only for the two Pi components with matching model, and sort dependencies/artifacts before `to_document()`.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/unit/test_recovery_install_plan.py tests/unit/test_recovery_manifest.py tests/unit/test_recovery_receipts.py`; all pass (platform-specific existing skips remain explicit). Run `python -m ruff check src/freeze_protect/recovery/install_plan.py tests/unit/test_recovery_install_plan.py`.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/install_plan.py tests/unit/test_recovery_install_plan.py tests/unit/recovery_helpers.py && git commit -m "feat(recovery): plan selected offline restore"`.

### Task 2: Reviewed, non-executable handoff instructions

**Files:** Create `src/freeze_protect/recovery/install_runbook.py`, `tests/unit/test_recovery_install_runbook.py`.

**Interfaces:** Consumes `InstallPlan` from Task 1. Produces `render_instructions(plan: InstallPlan) -> str` with one section per selected component, source/target distinction, required private kinds, DRAIN/OFF checkpoints, evidence limits and stop-on-failure wording.

- [ ] **Step 1: Write failing tests** `test_freeze_and_light_share_one_pi_heading_but_keep_two_checklists`, `test_roon_requires_isolated_bridge_and_dial_identity_checks`, `test_optional_gen4_is_read_only`, `test_untrusted_model_text_cannot_inject_markdown_instructions`, and `test_instructions_contain_no_live_write_or_supply_commands`. Assert no SSH, esptool, docker-exec, GPIO or playback command lines are emitted.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/unit/test_recovery_install_runbook.py`; expected missing module/function.
- [ ] **Step 3: Implement** `render_instructions` with fixed templates keyed by selected component ID. Keep untrusted model strings only in JSON, not interpolated into Markdown; show a shared Pi heading only when the selected Pi components have the same target label, and never claim a common installed baseline. Include the four unresolved fault classes for later physical acceptance without asserting measured timings.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/unit/test_recovery_install_runbook.py tests/unit/test_recovery_install_plan.py`; all pass. Run Ruff on both new files.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/install_runbook.py tests/unit/test_recovery_install_runbook.py && git commit -m "feat(recovery): render safe component handoffs"`.

### Task 3: Atomic public-only preparation

**Files:** Create `src/freeze_protect/recovery/install_package.py`, `tests/unit/test_recovery_install_package.py`.

**Interfaces:** Consumes `InstallPlan`, `build_install_plan`, `render_instructions`, `verify_bundle`, `verify_private`, `resolve_member` and signed `Artifact`. Produces `prepare_install_package(bundle: VerifiedBundle, plan: InstallPlan, output: Path, age_exe: Path | None) -> Path`.

- [ ] **Step 1: Write failing tests** `test_copies_only_selected_public_artifacts`, `test_private_verification_required_without_extraction`, `test_tamper_or_wrong_passphrase_leaves_no_output`, `test_receipt_change_during_copy_aborts_even_if_grade_is_unchanged`, `test_output_alias_into_bundle_is_rejected`, `test_existing_output_is_never_overwritten`, and `test_source_and_output_hashes_match`. Use signed fixture bundles and monkeypatched copy/private-verifier boundaries; assert no fixture private bytes in `plan.json`, README or public files.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/unit/test_recovery_install_package.py`; expected missing module/function.
- [ ] **Step 3: Implement** `prepare_install_package`. Check output parent and resolved containment, verify private archive when required, stage in a new sibling temporary directory, copy selected public members through `resolve_member`, rehash each, reverify source and recompute `build_install_plan` with the plan's selection/targets, compare canonical plan documents, write canonical `plan.json` and instructions, then rename once. Never copy `private.age` or `receipts/`.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/unit/test_recovery_install_package.py tests/unit/test_recovery_install_plan.py tests/unit/test_recovery_install_runbook.py`; all pass. Run Ruff on changed files.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/install_package.py tests/unit/test_recovery_install_package.py && git commit -m "feat(recovery): prepare verified public package"`.

### Task 4: Windows terminal installer and operator guide

**Files:** Create `src/freeze_protect/recovery/install_cli.py`, `tests/integration/test_recovery_install_cli.py`, `deployment/recovery-installer/README.md`; modify `pyproject.toml` to add `recovery-installer = "freeze_protect.recovery.install_cli:main"` under `[project.scripts]`.

**Interfaces:** Consumes Tasks 1–3. Produces `main(argv: list[str] | None = None) -> int`. Command arguments: `--bundle`, `--trusted-key`, `--output`, optional `--age`, and either both `--functions` (comma-separated) plus `--targets` (strict JSON file) or neither to enter guided terminal mode; `--include-gen4` is an explicit flag. Target JSON maps exact component IDs to objects with exactly `label` and `hardware_model` keys. CLI returns a redacted category and nonzero exit on failure, without untrusted exception text.

- [ ] **Step 1: Write failing integration tests** `test_explicit_selection_prepares_public_package`, `test_interactive_menu_selects_functions_and_reviews_before_prepare`, `test_partial_or_duplicate_target_json_is_rejected`, `test_sensitive_exception_is_redacted`, and `test_no_device_or_network_api_is_opened`. Assert matching canonical plans across both input modes and unchanged source-bundle bytes/receipts.
- [ ] **Step 2: Run red tests:** `python -m pytest -q tests/integration/test_recovery_install_cli.py`; expected missing CLI entry point.
- [ ] **Step 3: Implement** `main` with one parser and a strict JSON duplicate-key hook. Display verified bundle identity and grades before prompting; collect all target descriptions without defaults; review selections before calling `prepare_install_package`. Add the console script and a Windows-focused README that labels output `offline_prepared`, keeps age/signing secrets outside OneDrive, and reserves deployment for later reviewed procedures.
- [ ] **Step 4: Run green tests:** `python -m pytest -q tests/integration/test_recovery_install_cli.py tests/unit/test_recovery_install_*.py tests/unit/test_documentation_links.py` (expand the glob in PowerShell); all pass. Run full `python -m pytest -q` and `python -m ruff check .`, compare any failures with the pre-implementation baseline, then build/install a wheel in a temporary Windows venv and run `recovery-installer --help` plus fixture-only explicit mode. Do not report this as a live restore.
- [ ] **Step 5: Commit:** `git add src/freeze_protect/recovery/install_cli.py tests/integration/test_recovery_install_cli.py deployment/recovery-installer/README.md pyproject.toml && git commit -m "feat(recovery): add Windows preparation wizard"`.

## Final acceptance

- Review the entire branch against the spec with fresh context. Fix Important/Critical findings using a failing regression test, rerun the focused and full repository checks, then commit the fix.
- Record the exact head SHA, test counts and any unchanged pre-existing failures. Confirm a clean worktree and that no real OneDrive bundle, Pi, Docker host, Dial, Gen4 or electrical load was modified.
- Treat the output only as an offline preparation package; an actual known-good capture, second-machine download, restore drill and later write-capable installer remain separate evidence and authorisation gates.
