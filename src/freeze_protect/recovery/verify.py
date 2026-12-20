"""Independent verification of signed recovery bundle cores."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from .crypto import verify_signature
from .manifest import Manifest, parse_manifest, resolve_member, validate_selection


@dataclass(frozen=True)
class VerifiedBundle:
    root: Path
    manifest: Manifest
    trusted_key: bytes
    manifest_sha256: str


def _matches(path: Path, expected_size: int, expected_hash: str) -> bool:
    if not path.is_file():
        return False
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size == expected_size and digest.hexdigest() == expected_hash


def verify_bundle(root: Path, trusted_key: bytes) -> VerifiedBundle:
    """Trust paths only after checking the detached signature with an external key."""
    from .receipts import verify_receipt

    manifest_path = resolve_member(root, "manifest.json")
    signature_path = resolve_member(root, "manifest.sig")
    if manifest_path.stat().st_size > 1024 * 1024:
        raise ValueError("manifest exceeds size limit")
    raw = manifest_path.read_bytes()
    verify_signature(raw, signature_path.read_bytes(), trusted_key)
    manifest = parse_manifest(raw)
    validate_selection(manifest)
    expected_paths = set()
    for artifact in manifest.public_artifacts:
        path = resolve_member(root, f"public/{artifact.path}")
        if not _matches(path, artifact.size, artifact.sha256):
            raise ValueError("public artifact hash mismatch")
        expected_paths.add(path)
    public_root = resolve_member(root, "public")
    observed_paths = set(public_root.rglob("*")) if public_root.exists() else set()
    observed_files = set()
    for path in observed_paths:
        relative = path.relative_to(root).as_posix()
        resolve_member(root, relative)
        if path.is_file():
            observed_files.add(path)
        elif not path.is_dir():
            raise ValueError("unsupported public member")
    if observed_files != expected_paths:
        raise ValueError("unlisted public artifact")
    archive_path = resolve_member(root, "private.age")
    if manifest.private_archive is None:
        if archive_path.exists():
            raise ValueError("unlisted private archive")
    elif not _matches(archive_path, manifest.private_archive.size, manifest.private_archive.sha256):
        raise ValueError("private archive hash mismatch")
    receipt_root = resolve_member(root, "receipts")
    if not receipt_root.is_dir():
        raise ValueError("missing receipts directory")
    for path in receipt_root.iterdir():
        resolve_member(root, f"receipts/{path.name}")
        if not path.is_file() or path.suffix != ".json":
            raise ValueError("unexpected receipt member")
        verified_receipt = verify_receipt(path, trusted_key)
        receipt = verified_receipt.receipt
        component = next((item for item in manifest.components if item.id == receipt.component_id), None)
        if (receipt.bundle_id != manifest.bundle_id
                or receipt.manifest_sha256 != hashlib.sha256(raw).hexdigest()
                or component is None or component.device_id != receipt.device_id):
            raise ValueError("receipt does not match signed bundle identity")
    allowed_root = {"manifest.json", "manifest.sig", "public", "receipts"}
    if manifest.private_archive is not None:
        allowed_root.add("private.age")
    if {item.name for item in root.iterdir()} != allowed_root:
        raise ValueError("unexpected bundle root member")
    return VerifiedBundle(root, manifest, trusted_key, hashlib.sha256(raw).hexdigest())
