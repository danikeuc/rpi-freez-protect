"""USB capsule import validates encrypted members before local staging."""

import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from freeze_protect.recovery import pi_capsule, pi_import
from freeze_protect.recovery.manifest import canonical_json, parse_draft
from freeze_protect.recovery.seal import seal_bundle
from freeze_protect.recovery.verify import verify_bundle
from tests.unit.test_recovery_pi_capsule import _sources
from tests.unit.test_recovery_pi_sources import _fixture_root


def _fake_age(argv, *, capture_output=False, text=False, check=False):
    if argv[1] == "--version":
        return subprocess.CompletedProcess(argv, 0, stdout="age v1.3.2\n")
    if argv[1] in {"-p", "-d"}:
        source = Path(argv[-1]).read_bytes()
        Path(argv[argv.index("-o") + 1]).write_bytes(bytes(byte ^ 0xA5 for byte in source))
        return subprocess.CompletedProcess(argv, 0)
    raise AssertionError("unexpected age call")


def _capsule(tmp_path, monkeypatch, *, light=False):
    monkeypatch.setattr("freeze_protect.recovery.crypto.subprocess.run", _fake_age)
    monkeypatch.setattr("freeze_protect.recovery.pi_import._windows_acl_private", lambda _root: None,
                        raising=False)
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root, light=light)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    usb = tmp_path / "usb"
    usb.mkdir()
    return pi_capsule.capture_pi(root, scratch, usb / "capture", Path("fixture-age"), _source_map=sources)


def _verify(capsule, tmp_path):
    secure = tmp_path / "secure"
    secure.mkdir(exist_ok=True)
    return pi_import.verify_pi_capsule(capsule, Path("fixture-age"), secure)


def test_import_rejects_tampered_public_or_private_member(tmp_path, monkeypatch):
    capsule = _capsule(tmp_path, monkeypatch)
    verified = _verify(capsule, tmp_path)
    assert verified.index["status"] == "captured_local"
    public = next((capsule / "public").rglob("*.bin"))
    public.write_bytes(b"tampered")
    with pytest.raises(ValueError):
        _verify(capsule, tmp_path)
    public.write_bytes(b"fixture-public")
    encrypted = capsule / "private.age"
    encrypted.write_bytes(encrypted.read_bytes() + b"x")
    with pytest.raises(ValueError):
        _verify(capsule, tmp_path)


def test_rehashed_public_replacement_rejected_by_encrypted_commitment(tmp_path, monkeypatch):
    capsule = _capsule(tmp_path, monkeypatch)
    index_path = capsule / "index.json"
    index = json.loads(index_path.read_bytes())
    target = capsule / "public" / index["public_artifacts"][0]["path"]
    target.write_bytes(b"attacker replacement")
    index["public_artifacts"][0]["size"] = target.stat().st_size
    index["public_artifacts"][0]["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    index_path.write_bytes(canonical_json(index))
    with pytest.raises(ValueError):
        _verify(capsule, tmp_path)


def test_extra_unbound_private_kind_rejected(tmp_path, monkeypatch):
    capsule = _capsule(tmp_path, monkeypatch)
    archive = capsule / "private.age"
    decrypted = bytes(byte ^ 0xA5 for byte in archive.read_bytes())
    payload = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(decrypted), mode="r") as original:
        members = [(member, original.extractfile(member).read()) for member in original.getmembers()]
    with tarfile.open(fileobj=payload, mode="w") as changed:
        for member, raw in members:
            if member.name == "index.json":
                index = json.loads(raw)
                index[0]["kind"] = "unexpected_private_kind"
                raw = canonical_json(index)
                member.size = len(raw)
            changed.addfile(member, io.BytesIO(raw))
    archive.write_bytes(bytes(byte ^ 0xA5 for byte in payload.getvalue()))
    index_path = capsule / "index.json"
    capsule_index = json.loads(index_path.read_bytes())
    capsule_index["private_archive"]["size"] = archive.stat().st_size
    capsule_index["private_archive"]["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    capsule_index["private_kinds"].append("pi_freeze:unexpected_private_kind")
    index_path.write_bytes(canonical_json(capsule_index))
    with pytest.raises(ValueError):
        _verify(capsule, tmp_path)


def test_wrong_passphrase_leaves_no_stage(tmp_path, monkeypatch):
    capsule = _capsule(tmp_path, monkeypatch)

    def wrong_age(argv, **kwargs):
        if argv[1] == "--version":
            return subprocess.CompletedProcess(argv, 0, stdout="age v1.3.2\n")
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr("freeze_protect.recovery.crypto.subprocess.run", wrong_age)
    with pytest.raises(ValueError):
        _verify(capsule, tmp_path)
    assert not (tmp_path / "staged").exists()


def test_import_rejects_scratch_inside_onedrive(tmp_path, monkeypatch):
    capsule = _capsule(tmp_path, monkeypatch)
    sync = tmp_path / "OneDrive Personal"
    secure = sync / "scratch"
    secure.mkdir(parents=True)
    monkeypatch.setenv("OneDriveConsumer", str(sync))
    with pytest.raises(ValueError):
        pi_import.verify_pi_capsule(capsule, Path("fixture-age"), secure)


def test_windows_acl_rejects_other_reader(tmp_path, monkeypatch):
    scratch = tmp_path / "secure"
    scratch.mkdir()
    payload = json.dumps({
        "owner": "S-1-5-21-1000", "current": "S-1-5-21-1000",
        "rules": [
            {"sid": "S-1-5-21-1000", "type": "Allow"},
            {"sid": "S-1-5-32-545", "type": "Allow"},
        ],
    })
    monkeypatch.setattr("freeze_protect.recovery.pi_import.subprocess.run",
                        lambda *a, **kw: subprocess.CompletedProcess(a, 0, stdout=payload))
    with pytest.raises(ValueError):
        pi_import._windows_acl_private(scratch)
    restricted = json.dumps({
        "owner": "S-1-5-21-1000", "current": "S-1-5-21-1000",
        "rules": [
            {"sid": "S-1-5-21-1000", "type": "Allow"},
            {"sid": "S-1-5-18", "type": "Allow"},
        ],
    })
    monkeypatch.setattr("freeze_protect.recovery.pi_import.subprocess.run",
                        lambda *a, **kw: subprocess.CompletedProcess(a, 0, stdout=restricted))
    pi_import._windows_acl_private(scratch)


def test_link_or_path_traversal_rejected(tmp_path, monkeypatch):
    capsule = _capsule(tmp_path, monkeypatch)
    index_path = capsule / "index.json"
    index = json.loads(index_path.read_bytes())
    index["public_artifacts"][0]["path"] = "../outside"
    index_path.write_bytes(canonical_json(index))
    with pytest.raises(ValueError):
        _verify(capsule, tmp_path)


def test_no_plaintext_or_secret_path_in_status(tmp_path, monkeypatch):
    capsule = _capsule(tmp_path, monkeypatch)
    verified = _verify(capsule, tmp_path)
    assert "SECRET_CANARY" not in repr(verified)
    assert "/opt/rpi-freez-protect/fixture" not in repr(verified)
    staged = pi_import.stage_pi_bundle(verified, verified.secure_scratch / "staged", Path("fixture-age"))
    draft_bytes = (staged / "draft.json").read_bytes()
    assert b"SECRET_CANARY" not in draft_bytes
    assert b"/opt/rpi-freez-protect/fixture" not in draft_bytes


def test_v2_draft_offers_freeze_only_until_vm_present(tmp_path, monkeypatch):
    capsule = _capsule(tmp_path, monkeypatch, light=True)
    verified = _verify(capsule, tmp_path)
    staged = pi_import.stage_pi_bundle(verified, verified.secure_scratch / "staged", Path("fixture-age"))
    draft = parse_draft((staged / "draft.json").read_bytes())
    assert draft.schema_version == 2
    assert draft.functions == ("freeze",)
    assert {component.id for component in draft.components} == {"pi_freeze", "pi_light"}
    key = Ed25519PrivateKey.generate()
    key_path = tmp_path / "signing.pem"
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(b"fixture-password"),
    ))
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    sealed = seal_bundle(staged / "staging", tmp_path / "sealed", draft, Path("fixture-age"), key_path)
    trusted = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    verified_bundle = verify_bundle(sealed, trusted)
    assert verified_bundle.manifest.functions == ("freeze",)
