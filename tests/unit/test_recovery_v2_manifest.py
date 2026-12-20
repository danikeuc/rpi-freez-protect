"""The v2 Pi capture contract must not reinterpret existing signed v1 bundles."""

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from freeze_protect.recovery import manifest
from freeze_protect.recovery.crypto import encrypt_private, verify_private
from freeze_protect.recovery.install_plan import TargetSpec, build_install_plan
from freeze_protect.recovery.verify import verify_bundle
from tests.unit.recovery_helpers import make_install_bundle

NOW = "2026-10-20T12:00:00Z"
SHA = hashlib.sha256(b"fixture").hexdigest()
FREEZE_PUBLIC = ("hub", "paired_daemon", "node_red", "gateway")
FREEZE_PRIVATE = ("environment", "hub_database", "weather_identity", "node_red_state")
LIGHT_PUBLIC = ("light_controller", "light_driver", "camera_integration")
LIGHT_PRIVATE = ("light_environment", "light_database", "light_role_tokens", "light_tls")


def _component(component_id, public, private):
    return {
        "id": component_id, "device_id": "source-pi", "hardware_model": "Pi 4",
        "source_revision": "a" * 40, "capture_method": "fixture", "observed_at": NOW,
        "artifact_kinds": [*public, *private],
        "required_private_kinds": list(private),
    }


def _artifact(component_id, kind, classification):
    return {
        "component_id": component_id, "kind": kind,
        "path": f"{component_id}/{kind}.bin", "size": 7, "sha256": SHA,
        "classification": classification,
    }


def _draft(*, functions=("freeze",), include_light=True):
    components = [_component("pi_freeze", FREEZE_PUBLIC, FREEZE_PRIVATE)]
    artifacts = [
        _artifact("pi_freeze", kind, "public") for kind in FREEZE_PUBLIC
    ] + [_artifact("pi_freeze", kind, "private") for kind in FREEZE_PRIVATE]
    if include_light:
        components.append(_component("pi_light", LIGHT_PUBLIC, LIGHT_PRIVATE))
        artifacts.extend(_artifact("pi_light", kind, "public") for kind in LIGHT_PUBLIC)
        artifacts.extend(_artifact("pi_light", kind, "private") for kind in LIGHT_PRIVATE)
    return {
        "schema_version": 2, "bundle_id": "pi-v2-fixture", "created_at": NOW,
        "functions": list(functions), "components": components, "artifacts": artifacts,
    }


def _manifest_from_draft(draft):
    return {
        "schema_version": 2, "bundle_id": draft["bundle_id"],
        "created_at": draft["created_at"], "functions": draft["functions"],
        "components": draft["components"],
        "public_artifacts": [
            {key: value for key, value in item.items() if key != "classification"}
            for item in draft["artifacts"] if item["classification"] == "public"
        ],
        "private_archive": {"path": "private.age", "size": 7, "sha256": SHA},
    }


def test_v1_signed_bundle_and_installer_still_verify(tmp_path):
    root, _, trusted = make_install_bundle(tmp_path / "bundle", functions=("light",), include_gen4=False)
    raw = (root / "manifest.json").read_bytes()
    bundle = verify_bundle(root, trusted)
    plan = build_install_plan(
        bundle, ("light",), {"pi_light": TargetSpec("pi_light", "pi", "Pi 4")}
    )
    assert bundle.manifest.schema_version == 1
    assert tuple(item["id"] for item in plan.components) == ("pi_light",)
    assert (root / "manifest.json").read_bytes() == raw


def test_v2_requires_bound_private_kinds():
    draft = _draft()
    parsed = manifest.parse_draft(manifest.canonical_json(draft))
    assert parsed.schema_version == 2
    assert parsed.components[0].required_private_kinds == FREEZE_PRIVATE
    draft["components"][0]["required_private_kinds"].remove("hub_database")
    with pytest.raises(ValueError):
        manifest.parse_draft(manifest.canonical_json(draft))


def test_v2_rejects_missing_camera_vm_for_light():
    draft = _draft(functions=("freeze", "light"))
    with pytest.raises(ValueError, match="camera_adapter_vm"):
        manifest.validate_selection(
            manifest.parse_manifest(manifest.canonical_json(_manifest_from_draft(draft)))
        )


def test_v2_freeze_with_observed_pi_light_still_seals():
    parsed = manifest.parse_manifest(manifest.canonical_json(_manifest_from_draft(_draft())))
    manifest.validate_selection(parsed)
    assert manifest.required_components(2, "freeze") == frozenset({"pi_freeze"})
    assert manifest.required_components(2, "light") == frozenset({"pi_light", "camera_adapter_vm"})


def test_v2_rejects_unknown_or_duplicate_private_binding():
    draft = _draft()
    draft["components"][0]["required_private_kinds"].append("unknown_secret")
    with pytest.raises(ValueError):
        manifest.parse_draft(manifest.canonical_json(draft))
    draft = _draft()
    draft["components"][0]["required_private_kinds"].append("environment")
    with pytest.raises(ValueError):
        manifest.parse_draft(manifest.canonical_json(draft))


def test_v2_signed_binding_disagrees_with_encrypted_index():
    parsed = manifest.parse_manifest(manifest.canonical_json(_manifest_from_draft(_draft())))
    observed = frozenset({("pi_freeze", "environment")})
    with pytest.raises(ValueError, match="private"):
        manifest.require_private_bindings(parsed, observed)


def test_installer_uses_v2_dependencies(tmp_path):
    root, _, trusted = make_install_bundle(tmp_path / "bundle", functions=("light",), include_gen4=False)
    bundle = verify_bundle(root, trusted)
    assert tuple(item["id"] for item in build_install_plan(
        bundle, ("light",), {"pi_light": TargetSpec("pi_light", "pi", "Pi 4")}
    ).components) == ("pi_light",)
    assert manifest.required_components(2, "light") == frozenset({"pi_light", "camera_adapter_vm"})


def test_v2_private_index_binds_members_but_v1_stays_readable(tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir()
    (private / "secret.bin").write_bytes(b"fixture-secret")

    def fake_age(argv, *, capture_output=False, text=False, check=False):
        if argv[1] == "--version":
            return subprocess.CompletedProcess(argv, 0, stdout="age v1.3.2\n")
        if argv[1] in {"-p", "-d"}:
            shutil.copyfile(Path(argv[-1]), Path(argv[argv.index("-o") + 1]))
            return subprocess.CompletedProcess(argv, 0)
        raise AssertionError("unexpected age invocation")

    monkeypatch.setattr("freeze_protect.recovery.crypto.subprocess.run", fake_age)
    legacy = tmp_path / "legacy.age"
    encrypt_private(private, legacy, Path("fixture-age"))
    assert verify_private(legacy, Path("fixture-age"), temporary_root=tmp_path) == frozenset()
    v2 = tmp_path / "v2.age"
    encrypt_private(
        private, v2, Path("fixture-age"),
        bindings={"secret.bin": ("pi_freeze", "environment")},
    )
    assert verify_private(v2, Path("fixture-age"), temporary_root=tmp_path) == frozenset({("pi_freeze", "environment")})


def test_private_archive_plaintext_stays_inside_selected_scratch(tmp_path, monkeypatch):
    private = tmp_path / "encrypted-scratch" / "private"
    private.mkdir(parents=True)
    (private / "secret.bin").write_bytes(b"fixture-secret")
    archive = tmp_path / "bundle.age"
    observed = []

    def fake_age(argv, *, capture_output=False, text=False, check=False):
        if argv[1] == "--version":
            return subprocess.CompletedProcess(argv, 0, stdout="age v1.3.2\n")
        if argv[1] == "-p":
            tar_path = Path(argv[-1])
            observed.append(tar_path)
            shutil.copyfile(tar_path, Path(argv[argv.index("-o") + 1]))
            return subprocess.CompletedProcess(argv, 0)
        if argv[1] == "-d":
            tar_path = Path(argv[argv.index("-o") + 1])
            observed.append(tar_path)
            shutil.copyfile(Path(argv[-1]), tar_path)
            return subprocess.CompletedProcess(argv, 0)
        raise AssertionError("unexpected age invocation")

    monkeypatch.setattr("freeze_protect.recovery.crypto.subprocess.run", fake_age)
    encrypt_private(private, archive, Path("fixture-age"))
    assert verify_private(archive, Path("fixture-age"), temporary_root=private.parent) == frozenset()
    assert len(observed) == 2
    assert all(path.is_relative_to(private.parent) for path in observed)


def test_windows_light_examples_match_the_signed_selection_rules(tmp_path):
    import re

    from freeze_protect.recovery.install_cli import _parse_targets
    from freeze_protect.recovery.install_runbook import render_instructions
    from freeze_protect.recovery.verify import VerifiedBundle

    guide = Path(__file__).parents[2] / "deployment/recovery-installer/README.md"
    examples = re.findall(r"```json\n(.*?)\n```", guide.read_text(encoding="utf-8"), flags=re.DOTALL)
    v1, v2 = examples
    path = tmp_path / "targets.json"
    path.write_text(v1, encoding="utf-8")
    initial = _parse_targets(path)
    root, _, trusted = make_install_bundle(tmp_path / "bundle", functions=("light",), include_gen4=False)
    assert len(build_install_plan(verify_bundle(root, trusted), ("light",), initial).components) == 1

    draft = _draft(functions=("freeze", "light"))
    vm = _component("camera_adapter_vm", ("camera_adapter",), ("adapter_environment",))
    vm.update(device_id="adapter-vm", hardware_model="Linux VM")
    draft["components"].append(vm)
    draft["artifacts"].append(_artifact("camera_adapter_vm", "camera_adapter", "public"))
    parsed = manifest.parse_manifest(manifest.canonical_json(_manifest_from_draft(draft)))
    manifest.validate_selection(parsed)
    (tmp_path / "receipts").mkdir()
    fixture = VerifiedBundle(tmp_path, parsed, trusted, SHA)
    with pytest.raises(ValueError, match="target descriptions"):
        build_install_plan(fixture, ("light",), initial)
    path.write_text(v2, encoding="utf-8")
    plan = build_install_plan(fixture, ("light",), _parse_targets(path))
    assert {row["id"] for row in plan.components} == {"pi_light", "camera_adapter_vm"}
    assert "adapter_environment" in plan.private_kinds
    instructions = render_instructions(plan)
    assert "light-dial.conf" in instructions and "Camera adapter VM" in instructions
    assert "35-time-ready.conf" in instructions and "commissioned" in instructions
