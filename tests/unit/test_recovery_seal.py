import hashlib
import json
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from freeze_protect.recovery.manifest import parse_draft
from freeze_protect.recovery.seal import seal_bundle


@pytest.fixture
def prepared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, object, Path]:
    staging = tmp_path / "staging"
    staging.mkdir()
    draft = {
        "schema_version": 1,
        "bundle_id": "fixture-bundle",
        "created_at": "2026-10-20T12:00:00Z",
        "functions": ["freeze"],
        "components": [
            {
                "id": "pi_freeze",
                "device_id": "pi-a",
                "hardware_model": "Pi 4",
                "source_revision": "a" * 40,
                "capture_method": "fixture",
                "observed_at": "2026-10-20T12:00:00Z",
                "artifact_kinds": ["hub", "paired_daemon", "node_red", "gateway", "environment"],
            }
        ],
        "artifacts": [],
    }
    for kind in ("hub", "paired_daemon", "node_red", "gateway", "environment"):
        name = f"pi/{kind}.bin"
        target = staging / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(b"fixture-token" if kind == "environment" else b"known-app")
        draft["artifacts"].append(
            {
                "component_id": "pi_freeze",
                "kind": kind,
                "path": name,
                "classification": "private" if kind == "environment" else "public",
                "size": target.stat().st_size,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            }
        )
    key = Ed25519PrivateKey.generate()
    key_path = tmp_path / "signing.pem"
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"fixture-password"),
        )
    )
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    return staging, tmp_path / "bundle", parse_draft(json.dumps(draft).encode()), key_path


@pytest.fixture(autouse=True)
def fake_age(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_encrypt(source_dir: Path, output: Path, age_exe: Path) -> None:
        assert source_dir.exists()
        output.write_bytes(b"encrypted-fixture")

    monkeypatch.setattr("freeze_protect.recovery.seal.encrypt_private", fake_encrypt)


def test_changed_source_does_not_seal(prepared: tuple[Path, Path, object, Path]) -> None:
    staging, output, draft, key = prepared
    (staging / "pi" / "hub.bin").write_bytes(b"changed after capture")
    with pytest.raises(ValueError, match="changed"):
        seal_bundle(staging, output, draft, Path("age"), key)
    assert not output.exists()


def test_missing_source_does_not_seal(prepared: tuple[Path, Path, object, Path]) -> None:
    staging, output, draft, key = prepared
    (staging / "pi" / "gateway.bin").unlink()
    with pytest.raises(ValueError, match="missing"):
        seal_bundle(staging, output, draft, Path("age"), key)
    assert not output.exists()


def test_changed_private_source_does_not_seal(prepared: tuple[Path, Path, object, Path]) -> None:
    staging, output, draft, key = prepared
    (staging / "pi" / "environment.bin").write_bytes(b"new-fixture-token")
    with pytest.raises(ValueError, match="changed"):
        seal_bundle(staging, output, draft, Path("age"), key)
    assert not output.exists()


def test_link_swap_does_not_seal(prepared: tuple[Path, Path, object, Path], tmp_path: Path) -> None:
    staging, output, draft, key = prepared
    source = staging / "pi" / "hub.bin"
    outside = tmp_path / "outside.bin"
    outside.write_bytes(source.read_bytes())
    source.unlink()
    try:
        os.symlink(outside, source)
    except OSError:
        pytest.skip("symlink creation is not permitted by this Windows host")
    with pytest.raises(ValueError, match="linked"):
        seal_bundle(staging, output, draft, Path("age"), key)
    assert not output.exists()


def test_existing_destination_is_untouched(prepared: tuple[Path, Path, object, Path]) -> None:
    staging, output, draft, key = prepared
    output.mkdir()
    marker = output / "marker"
    marker.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        seal_bundle(staging, output, draft, Path("age"), key)
    assert marker.read_bytes() == b"old"


def test_seal_hides_private_path_and_signs_exact_bytes(prepared: tuple[Path, Path, object, Path]) -> None:
    from freeze_protect.recovery.crypto import verify_signature

    staging, output, draft, key_path = prepared
    seal_bundle(staging, output, draft, Path("age"), key_path)
    raw = (output / "manifest.json").read_bytes()
    assert b"environment.bin" not in raw
    assert b"fixture-token" not in raw
    private_key = serialization.load_pem_private_key(key_path.read_bytes(), b"fixture-password")
    trusted_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    verify_signature(raw, (output / "manifest.sig").read_bytes(), trusted_key)


def test_private_seal_copy_stays_on_staging_volume(
    prepared: tuple[Path, Path, object, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    staging, output, draft, key = prepared

    def check_private_temp(source_dir: Path, encrypted: Path, _age: Path) -> None:
        assert source_dir.parent == staging.parent
        encrypted.write_bytes(b"encrypted-fixture")

    monkeypatch.setattr("freeze_protect.recovery.seal.encrypt_private", check_private_temp)
    seal_bundle(staging, output, draft, Path("age"), key)
