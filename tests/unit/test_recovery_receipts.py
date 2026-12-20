import hashlib
from dataclasses import asdict
from pathlib import Path

import pytest
from recovery_helpers import make_bundle

from freeze_protect.recovery.crypto import sign_bytes
from freeze_protect.recovery.manifest import canonical_json
from freeze_protect.recovery.receipts import (
    Receipt,
    VerifiedReceipt,
    append_receipt,
    grade_component,
    import_receipt,
    verify_receipt,
)
from freeze_protect.recovery.verify import verify_bundle


def _receipt(
    phase: str, *, manifest_hash: str, bundle: str = "fixture-bundle", device: str = "pi-a",
    machine: str = "fixture-host", result: str = "passed",
) -> Receipt:
    return Receipt.new(
        bundle_id=bundle,
        manifest_sha256=manifest_hash,
        component_id="pi_freeze",
        device_id=device,
        phase=phase,
        result=result,
        evidence_hash="a" * 64,
        machine_id=machine,
    )


def test_duplicate_receipt_id_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, key, _ = make_bundle(tmp_path / "bundle")
    digest = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    receipt = _receipt("uploaded", manifest_hash=digest)
    append_receipt(root, receipt, key)
    with pytest.raises(FileExistsError):
        append_receipt(root, receipt, key)


def test_unsigned_and_foreign_receipts_are_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    digest = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    unsigned = tmp_path / "unsigned.json"
    unsigned.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        import_receipt(root, unsigned, trusted)
    foreign_receipt = _receipt("uploaded", manifest_hash=digest, bundle="foreign")
    foreign_payload = canonical_json(asdict(foreign_receipt))
    foreign_signature = sign_bytes(foreign_payload, key)
    foreign_copy = tmp_path / "foreign.json"
    foreign_copy.write_bytes(canonical_json({"receipt": asdict(foreign_receipt), "signature": foreign_signature.hex()}))
    with pytest.raises(ValueError, match="bundle"):
        import_receipt(root, foreign_copy, trusted)


def test_only_matching_chain_becomes_recoverable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    digest = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    bundle = verify_bundle(root, trusted)
    restore = verify_receipt(append_receipt(root, _receipt("restore_tested", manifest_hash=digest), key), trusted)
    assert grade_component(bundle, [restore], "pi_freeze", "pi-a") != "recoverable"
    uploaded = verify_receipt(append_receipt(root, _receipt("uploaded", manifest_hash=digest), key), trusted)
    cloud = verify_receipt(append_receipt(root, _receipt("cloud_verified", manifest_hash=digest, machine="other-host"), key), trusted)
    assert grade_component(bundle, [uploaded, cloud, restore], "pi_freeze", "pi-a") == "recoverable"
    assert grade_component(bundle, [uploaded, cloud, restore], "pi_freeze", "wrong-device") != "recoverable"
    with pytest.raises(ValueError, match="device"):
        append_receipt(root, _receipt("restore_tested", manifest_hash=digest, device="foreign"), key)


def test_same_machine_or_forged_payload_cannot_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    digest = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    bundle = verify_bundle(root, trusted)
    uploaded = verify_receipt(append_receipt(root, _receipt("uploaded", manifest_hash=digest), key), trusted)
    cloud = verify_receipt(append_receipt(root, _receipt("cloud_verified", manifest_hash=digest), key), trusted)
    restore = verify_receipt(append_receipt(root, _receipt("restore_tested", manifest_hash=digest), key), trusted)
    assert grade_component(bundle, [uploaded, cloud, restore], "pi_freeze", "pi-a") != "recoverable"
    forged = VerifiedReceipt(_receipt("restore_tested", manifest_hash=digest), uploaded.payload, uploaded.signature)
    with pytest.raises(ValueError, match="payload"):
        grade_component(bundle, [uploaded, forged], "pi_freeze", "pi-a")


def test_receipt_cannot_cross_resealed_bundle_with_same_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    digest = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    source = append_receipt(root, _receipt("uploaded", manifest_hash=digest), key)
    original_key = key.read_bytes()
    other, _, _ = make_bundle(tmp_path / "other")
    changed = (other / "manifest.json").read_bytes().replace(
        b'"hardware_model":"Pi 4"', b'"hardware_model":"Pi 5"'
    )
    assert changed != (other / "manifest.json").read_bytes()
    (other / "manifest.json").write_bytes(changed)
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = serialization.load_pem_private_key(original_key, password=b"fixture-password")
    assert isinstance(private, Ed25519PrivateKey)
    (other / "manifest.sig").write_bytes(private.sign(changed))
    with pytest.raises(ValueError, match="another bundle"):
        import_receipt(other, source, trusted)


def test_failed_restore_downgrades_prior_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    digest = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    bundle = verify_bundle(root, trusted)
    evidence = [
        verify_receipt(append_receipt(root, _receipt(phase, manifest_hash=digest, machine=machine), key), trusted)
        for phase, machine in (("uploaded", "fixture-host"), ("cloud_verified", "other-host"),
                               ("restore_tested", "fixture-host"))
    ]
    assert grade_component(bundle, evidence, "pi_freeze", "pi-a") == "recoverable"
    failed = verify_receipt(append_receipt(root, _receipt(
        "restore_tested", manifest_hash=digest, result="failed"
    ), key), trusted)
    assert grade_component(bundle, [*evidence, failed], "pi_freeze", "pi-a") != "recoverable"


def test_wrong_signing_key_does_not_poison_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, trusted = make_bundle(tmp_path / "bundle")
    _, wrong_key, _ = make_bundle(tmp_path / "wrong")
    digest = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    with pytest.raises(ValueError):
        append_receipt(root, _receipt("uploaded", manifest_hash=digest), wrong_key)
    assert list((root / "receipts").iterdir()) == []
    verify_bundle(root, trusted)
