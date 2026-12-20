import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from freeze_protect.recovery import cli as recovery_cli
from freeze_protect.recovery.cli import main


def test_verify_private_requires_and_uses_selected_secure_scratch(tmp_path, monkeypatch):
    trusted = tmp_path / "trusted.key"
    trusted.write_bytes(b"k" * 32)
    scratch = tmp_path / "encrypted-scratch"
    scratch.mkdir()
    bundle = SimpleNamespace(
        root=tmp_path / "bundle",
        manifest=SimpleNamespace(private_archive=object(), bundle_id="fixture", schema_version=1),
    )
    seen = []
    monkeypatch.setattr(recovery_cli, "verify_bundle", lambda *_args: bundle)
    monkeypatch.setattr(recovery_cli, "validate_secure_scratch",
                        lambda selected, against: seen.append((selected, against)) or selected,
                        raising=False)
    monkeypatch.setattr(recovery_cli, "verify_private",
                        lambda _archive, _age, *, temporary_root: seen.append(temporary_root) or frozenset())
    with pytest.raises(SystemExit):
        main(["verify-private", "--bundle", str(bundle.root), "--trusted-key", str(trusted),
              "--age", "fixture-age"])
    assert main(["verify-private", "--bundle", str(bundle.root), "--trusted-key", str(trusted),
                 "--age", "fixture-age", "--scratch", str(scratch)]) == 0
    assert seen == [(scratch, bundle.root), scratch]


def _draft(staging: Path) -> dict[str, object]:
    components = [
        ("pi_freeze", "pi-a", ["hub", "paired_daemon", "node_red", "gateway", "environment"]),
        ("gen4_28ct", "display-a", ["app"]),
    ]
    artifacts = []
    for component, _, kinds in components:
        for kind in kinds:
            name = f"{component}/{kind}.bin"
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = b"fixture-token" if kind == "environment" else b"public-fixture"
            path.write_bytes(data)
            artifacts.append({
                "component_id": component,
                "kind": kind,
                "path": name,
                "classification": "private" if kind == "environment" else "public",
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
    return {
        "schema_version": 1,
        "bundle_id": "fixture-bundle",
        "created_at": "2026-10-20T12:00:00Z",
        "functions": ["freeze"],
        "components": [{
            "id": component,
            "device_id": device,
            "hardware_model": "fixture-model",
            "source_revision": "a" * 40,
            "capture_method": "fixture",
            "observed_at": "2026-10-20T12:00:00Z",
            "artifact_kinds": kinds,
        } for component, device, kinds in components],
        "artifacts": artifacts,
    }


def test_fixture_drill_is_component_specific_and_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    draft_path = tmp_path / "draft.json"
    draft_path.write_text(json.dumps(_draft(staging)), encoding="utf-8")
    onedrive = tmp_path / "OneDrive"
    onedrive.mkdir()
    monkeypatch.setenv("OneDriveConsumer", str(onedrive))
    monkeypatch.delenv("OneDriveCommercial", raising=False)
    key = tmp_path / "signing.pem"
    public_key = tmp_path / "trusted.pub"
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    monkeypatch.setattr("freeze_protect.recovery.cli.getpass.getpass", lambda _: "fixture-password")
    monkeypatch.setattr(
        "freeze_protect.recovery.seal.encrypt_private",
        lambda _source, output, _age: output.write_bytes(b"encrypted-fixture"),
    )
    assert main(["init-trust", "--key", str(key), "--public-key", str(public_key),
                 "--onedrive-root", str(onedrive)]) == 0
    bundle = tmp_path / "bundle"
    assert main(["seal", "--draft", str(draft_path), "--staging", str(staging),
                 "--output", str(bundle), "--age", "fixture-age", "--signing-key", str(key)]) == 0
    assert main(["verify", "--bundle", str(bundle), "--trusted-key", str(public_key)]) == 0
    assert main(["copy-onedrive", "--bundle", str(bundle), "--trusted-key", str(public_key),
                 "--onedrive-root", str(onedrive)]) == 0
    evidence = tmp_path / "redacted-evidence.txt"
    evidence.write_bytes(b"fixture sync confirmed")
    assert main(["record-uploaded", "--bundle", str(bundle), "--trusted-key", str(public_key),
                 "--signing-key", str(key), "--evidence-file", str(evidence),
                 "--sync-confirmed"]) == 0
    download = tmp_path / "download"
    shutil.copytree(onedrive / "fixture-bundle", download)
    monkeypatch.setattr("freeze_protect.recovery.cloud.platform.node", lambda: "second-host")
    assert main(["verify-download", "--download", str(download), "--trusted-key", str(public_key),
                 "--signing-key", str(key), "--origin-machine-id", "origin-host",
                 "--origin-onedrive-root", str(onedrive)]) == 0
    for receipt in (download / "receipts").glob("*.json"):
        assert main(["import-receipt", "--bundle", str(bundle), "--trusted-key", str(public_key),
                     "--receipt", str(receipt)]) == 0
    evidence.write_bytes(b"fixture restore test passed")
    assert main(["record-restore", "--bundle", str(bundle), "--trusted-key", str(public_key),
                 "--signing-key", str(key), "--component", "pi_freeze", "--device", "pi-a",
                 "--evidence-file", str(evidence), "--result", "passed", "--reviewed"]) == 0
    assert main(["status", "--bundle", str(bundle), "--trusted-key", str(public_key)]) == 0
    output = capsys.readouterr()
    grades = json.loads(output.out.splitlines()[-1])["grades"]
    assert grades["pi_freeze"] == "recoverable"
    assert grades["gen4_28ct"] != "recoverable"
    assert "fixture-token" not in output.out + output.err
    assert "fixture-token" not in (bundle / "manifest.json").read_text(encoding="utf-8")
    assert all(b"fixture-token" not in path.read_bytes() for path in (bundle / "receipts").glob("*.json"))
