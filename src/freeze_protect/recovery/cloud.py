"""Conservative local OneDrive handoff and independent-download evidence."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import tempfile
from pathlib import Path

from .receipts import Receipt, append_receipt
from .verify import VerifiedBundle, verify_bundle


def resolve_personal_onedrive_root(candidate: Path) -> Path:
    """Accept only the active personal sync root, never an alias or business root."""
    configured = os.environ.get("OneDriveConsumer")
    if not configured:
        raise ValueError("personal OneDrive root is not identifiable")
    personal = Path(configured)
    if not candidate.is_dir() or not personal.is_dir():
        raise ValueError("personal OneDrive root is unavailable")
    for root in (candidate, personal):
        for part in (root, *root.parents):
            if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
                raise ValueError("linked OneDrive root is not accepted")
    if candidate.absolute() != personal.absolute() or candidate.resolve() != personal.resolve():
        raise ValueError("selected path is not the personal OneDrive root")
    business = os.environ.get("OneDriveCommercial")
    if business and Path(business).exists() and personal.resolve() == Path(business).resolve():
        raise ValueError("personal and business OneDrive roots are ambiguous")
    return personal.resolve()


def _sync_files(root: Path) -> None:
    for path in root.rglob("*"):
        if path.is_file():
            with path.open("rb+") as source:
                os.fsync(source.fileno())


def copy_to_onedrive(bundle: VerifiedBundle, onedrive_root: Path) -> Path:
    """Copy a verified core to a new local sync-folder entry; status is copy_pending."""
    verify_bundle(bundle.root, bundle.trusted_key)
    if not onedrive_root.is_dir() or onedrive_root.is_symlink():
        raise ValueError("OneDrive destination must be an existing real directory")
    if bundle.root.resolve().is_relative_to(onedrive_root.resolve()):
        raise ValueError("source bundle must be outside OneDrive")
    destination = onedrive_root / bundle.manifest.bundle_id
    if destination.exists():
        raise FileExistsError("OneDrive bundle destination already exists")
    # A changed source must fail verification before any bytes enter the sync root.
    # A sibling stays on the same volume, so the final directory rename is atomic.
    with tempfile.TemporaryDirectory(prefix=".recovery-copy-", dir=onedrive_root.parent) as temporary:
        temp_path = Path(temporary)
        shutil.copytree(bundle.root, temp_path, dirs_exist_ok=True, symlinks=True)
        staged = verify_bundle(temp_path, bundle.trusted_key)
        if staged.manifest_sha256 != bundle.manifest_sha256:
            raise ValueError("source bundle changed during copy")
        _sync_files(temp_path)
        if destination.exists():
            raise FileExistsError("OneDrive bundle destination already exists")
        temp_path.rename(destination)
    return destination


def verify_download(
    downloaded_root: Path, trusted_key: bytes, origin_machine_id: str,
    signing_key: Path, origin_onedrive_root: Path,
) -> tuple[Path, ...]:
    """Sign cloud evidence only after verifying an independent second-host download."""
    machine_id = platform.node()
    if not origin_machine_id or not machine_id or machine_id.casefold() == origin_machine_id.casefold():
        raise ValueError("same machine cannot verify its own OneDrive copy")
    if downloaded_root.resolve().is_relative_to(origin_onedrive_root.resolve()):
        raise ValueError("download inside originating OneDrive folder is not independent")
    bundle = verify_bundle(downloaded_root, trusted_key)
    evidence = hashlib.sha256((downloaded_root / "manifest.json").read_bytes()).hexdigest()
    receipts = []
    for component in bundle.manifest.components:
        receipt = Receipt.new(
            bundle_id=bundle.manifest.bundle_id,
            manifest_sha256=bundle.manifest_sha256,
            component_id=component.id,
            device_id=component.device_id,
            phase="cloud_verified",
            result="passed",
            evidence_hash=evidence,
            machine_id=machine_id,
        )
        receipts.append(append_receipt(downloaded_root, receipt, signing_key))
    return tuple(receipts)
