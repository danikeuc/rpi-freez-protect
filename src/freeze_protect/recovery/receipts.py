"""Append-only signed evidence receipts and conservative recovery grades."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from .crypto import sign_for_manifest, verify_signature
from .manifest import canonical_json, parse_manifest, resolve_member
from .verify import VerifiedBundle

_HASH = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
_PHASES = frozenset({"uploaded", "cloud_verified", "restore_tested"})
_RESULTS = frozenset({"passed", "failed"})


@dataclass(frozen=True)
class Receipt:
    id: str
    bundle_id: str
    manifest_sha256: str
    component_id: str
    device_id: str
    phase: str
    timestamp: str
    result: str
    evidence_hash: str
    machine_id: str

    @classmethod
    def new(
        cls, *, bundle_id: str, manifest_sha256: str, component_id: str, device_id: str, phase: str,
        result: str, evidence_hash: str, machine_id: str,
    ) -> Receipt:
        return cls(
            uuid.uuid4().hex, bundle_id, manifest_sha256, component_id, device_id, phase,
            datetime.now(UTC).isoformat(), result, evidence_hash, machine_id,
        )


@dataclass(frozen=True)
class VerifiedReceipt:
    receipt: Receipt
    payload: bytes
    signature: bytes


def _validate(receipt: Receipt) -> None:
    for label, value in (
        ("receipt ID", receipt.id), ("bundle ID", receipt.bundle_id),
        ("component ID", receipt.component_id), ("device ID", receipt.device_id),
        ("machine ID", receipt.machine_id),
    ):
        if not isinstance(value, str) or not _ID.fullmatch(value):
            raise ValueError(f"invalid {label}")
    if receipt.phase not in _PHASES or receipt.result not in _RESULTS:
        raise ValueError("invalid receipt phase or result")
    if not isinstance(receipt.manifest_sha256, str) or not _HASH.fullmatch(receipt.manifest_sha256):
        raise ValueError("invalid manifest hash")
    if not isinstance(receipt.evidence_hash, str) or not _HASH.fullmatch(receipt.evidence_hash):
        raise ValueError("invalid evidence hash")
    try:
        datetime.fromisoformat(receipt.timestamp)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid receipt timestamp") from exc


def _payload(receipt: Receipt) -> bytes:
    _validate(receipt)
    return canonical_json(asdict(receipt))


def append_receipt(root: Path, receipt: Receipt, signing_key: Path) -> Path:
    """Create one signed receipt without modifying the sealed core."""
    manifest_bytes = resolve_member(root, "manifest.json").read_bytes()
    manifest = parse_manifest(manifest_bytes)
    component = next((item for item in manifest.components if item.id == receipt.component_id), None)
    if (receipt.bundle_id != manifest.bundle_id
            or receipt.manifest_sha256 != hashlib.sha256(manifest_bytes).hexdigest()
            or component is None or component.device_id != receipt.device_id):
        raise ValueError("receipt does not match bundle component and device")
    payload = _payload(receipt)
    signature = sign_for_manifest(
        payload, manifest_bytes, resolve_member(root, "manifest.sig").read_bytes(), signing_key
    )
    destination = resolve_member(root, f"receipts/{receipt.id}.json")
    envelope = canonical_json({"receipt": asdict(receipt), "signature": signature.hex()})
    with destination.open("xb") as output:
        output.write(envelope)
    return destination


def verify_receipt(path: Path, trusted_key: bytes) -> VerifiedReceipt:
    try:
        if path.stat().st_size > 1024 * 1024:
            raise ValueError("signed receipt exceeds size limit")
        raw = path.read_bytes()
        envelope = json.loads(raw)
        if not isinstance(envelope, dict) or set(envelope) != {"receipt", "signature"}:
            raise ValueError("invalid receipt envelope")
        if canonical_json(envelope) != raw or not isinstance(envelope["receipt"], dict):
            raise ValueError("noncanonical receipt envelope")
        if set(envelope["receipt"]) != set(Receipt.__dataclass_fields__):
            raise ValueError("invalid receipt fields")
        receipt = Receipt(**envelope["receipt"])
        payload = _payload(receipt)
        signature = bytes.fromhex(envelope["signature"])
        verify_signature(payload, signature, trusted_key)
    except (UnicodeError, json.JSONDecodeError, TypeError, KeyError) as exc:
        raise ValueError("invalid signed receipt") from exc
    return VerifiedReceipt(receipt, payload, signature)


def import_receipt(root: Path, signed_receipt: Path, trusted_key: bytes) -> Path:
    from .verify import verify_bundle

    verified = verify_receipt(signed_receipt, trusted_key)
    bundle = verify_bundle(root, trusted_key)
    manifest = bundle.manifest
    if verified.receipt.bundle_id != manifest.bundle_id or verified.receipt.manifest_sha256 != bundle.manifest_sha256:
        raise ValueError("receipt belongs to another bundle")
    component = next((item for item in manifest.components if item.id == verified.receipt.component_id), None)
    if component is None or component.device_id != verified.receipt.device_id:
        raise ValueError("receipt belongs to another component or device")
    destination = resolve_member(root, f"receipts/{verified.receipt.id}.json")
    with destination.open("xb") as output:
        output.write(signed_receipt.read_bytes())
    return destination


def grade_component(
    bundle: VerifiedBundle, receipts: Sequence[VerifiedReceipt], component_id: str, device_id: str
) -> str:
    component = next((item for item in bundle.manifest.components if item.id == component_id), None)
    if component is None or component.device_id != device_id:
        return "not_in_bundle"
    matching = []
    for item in receipts:
        verify_signature(item.payload, item.signature, bundle.trusted_key)
        receipt = item.receipt
        if item.payload != _payload(receipt):
            raise ValueError("verified receipt payload mismatch")
        if (receipt.bundle_id == bundle.manifest.bundle_id
                and receipt.manifest_sha256 == bundle.manifest_sha256
                and receipt.component_id == component_id and receipt.device_id == device_id):
            matching.append(receipt)
    # Evidence is append-only. A failure cannot be silently overwritten by an earlier pass.
    if any(item.result == "failed" for item in matching):
        return "failed_evidence"
    matching = [item for item in matching if item.result == "passed"]
    phases = {item.phase for item in matching}
    separate_cloud_machine = any(
        uploaded.machine_id != cloud.machine_id
        for uploaded in matching if uploaded.phase == "uploaded"
        for cloud in matching if cloud.phase == "cloud_verified"
    )
    if {"uploaded", "cloud_verified", "restore_tested"} <= phases and separate_cloud_machine:
        return "recoverable"
    if "cloud_verified" in phases and separate_cloud_machine:
        return "cloud_verified"
    if "uploaded" in phases:
        return "uploaded"
    return "prepared_not_tested"


def evidence_hash(redacted_evidence: bytes) -> str:
    return hashlib.sha256(redacted_evidence).hexdigest()
