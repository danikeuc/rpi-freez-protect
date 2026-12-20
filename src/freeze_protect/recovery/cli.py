"""Windows-friendly offline recovery bundle command-line workflow."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import platform
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .cloud import copy_to_onedrive, resolve_personal_onedrive_root, verify_download
from .crypto import verify_private
from .manifest import parse_draft, require_private_bindings
from .pi_import import validate_secure_scratch
from .receipts import (
    Receipt,
    append_receipt,
    grade_component,
    import_receipt,
    verify_receipt,
)
from .seal import seal_bundle
from .verify import verify_bundle


def _output(**fields: object) -> None:
    print(json.dumps(fields, sort_keys=True, separators=(",", ":")))


def _trusted(path: str) -> bytes:
    key = Path(path).read_bytes()
    if len(key) != 32:
        raise ValueError("trusted public key must contain 32 raw bytes")
    return key


def _add_verify_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--trusted-key", required=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="recovery-bundle")
    verbs = parser.add_subparsers(dest="verb", required=True)
    init = verbs.add_parser("init-trust", help="Create an encrypted signing key and enrolled public key")
    init.add_argument("--key", required=True)
    init.add_argument("--public-key", required=True)
    init.add_argument("--onedrive-root", required=True)
    seal = verbs.add_parser("seal", help="Seal operator-staged, classified artifacts")
    for option in ("draft", "staging", "output", "age", "signing-key"):
        seal.add_argument(f"--{option}", required=True)
    verify = verbs.add_parser("verify", help="Verify a bundle against an enrolled trust key")
    _add_verify_options(verify)
    private = verbs.add_parser("verify-private", help="Interactively inspect encrypted archive integrity")
    _add_verify_options(private)
    private.add_argument("--age", required=True)
    private.add_argument("--scratch", required=True, help="Existing restricted encrypted local scratch directory")
    copy = verbs.add_parser("copy-onedrive", help="Copy to local OneDrive folder as pending")
    _add_verify_options(copy)
    copy.add_argument("--onedrive-root", required=True)
    uploaded = verbs.add_parser("record-uploaded", help="Attest that OneDrive sync completed")
    _add_verify_options(uploaded)
    uploaded.add_argument("--signing-key", required=True)
    uploaded.add_argument("--evidence-file", required=True)
    uploaded.add_argument("--sync-confirmed", action="store_true", required=True)
    download = verbs.add_parser("verify-download", help="Verify a second-machine downloaded copy")
    for option in ("download", "trusted-key", "signing-key", "origin-machine-id", "origin-onedrive-root"):
        download.add_argument(f"--{option}", required=True)
    imported = verbs.add_parser("import-receipt", help="Import a signed receipt")
    _add_verify_options(imported)
    imported.add_argument("--receipt", required=True)
    restore = verbs.add_parser("record-restore", help="Record a reviewed, disconnected-load restore test")
    _add_verify_options(restore)
    for option in ("signing-key", "component", "device", "evidence-file"):
        restore.add_argument(f"--{option}", required=True)
    restore.add_argument("--result", choices=("passed", "failed"), required=True)
    restore.add_argument("--reviewed", action="store_true", required=True)
    status = verbs.add_parser("status", help="Report only verified, component-specific grades")
    _add_verify_options(status)
    return parser


def _init_trust(key_path: Path, public_path: Path, onedrive_root: Path) -> None:
    if key_path.resolve().is_relative_to(onedrive_root.resolve()):
        raise ValueError("signing key must be outside OneDrive")
    if key_path.exists() or public_path.exists():
        raise FileExistsError("trust file already exists")
    if not key_path.parent.is_dir() or not public_path.parent.is_dir():
        raise ValueError("trust destination parent must already exist")
    first = getpass.getpass("New signing-key passphrase: ")
    second = getpass.getpass("Confirm signing-key passphrase: ")
    if len(first) < 12 or first != second:
        raise ValueError("passphrase mismatch or fewer than 12 characters")
    private = Ed25519PrivateKey.generate()
    pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(first.encode("utf-8")),
    )
    trusted = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    with key_path.open("xb") as destination:
        destination.write(pem)
    with public_path.open("xb") as destination:
        destination.write(trusted)
    _output(trust_fingerprint=hashlib.sha256(trusted).hexdigest(), status="trust_created")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.verb == "init-trust":
        _init_trust(Path(args.key), Path(args.public_key), Path(args.onedrive_root))
    elif args.verb == "seal":
        draft = parse_draft(Path(args.draft).read_bytes())
        sealed_path = seal_bundle(
            Path(args.staging), Path(args.output), draft, Path(args.age), Path(args.signing_key)
        )
        _output(bundle_id=draft.bundle_id, bundle_path=str(sealed_path), status="prepared_not_tested")
    elif args.verb == "verify-download":
        download_receipts = verify_download(
            Path(args.download), _trusted(args.trusted_key), args.origin_machine_id,
            Path(args.signing_key), Path(args.origin_onedrive_root),
        )
        _output(receipts=[str(path) for path in download_receipts], status="cloud_verified_receipts_created")
    else:
        bundle = verify_bundle(Path(args.bundle), _trusted(args.trusted_key))
        if args.verb == "verify":
            _output(bundle_id=bundle.manifest.bundle_id, status="verified_local")
        elif args.verb == "verify-private":
            if bundle.manifest.private_archive is None:
                raise ValueError("bundle has no private archive")
            scratch = validate_secure_scratch(Path(args.scratch), bundle.root)
            observed = verify_private(bundle.root / "private.age", Path(args.age), temporary_root=scratch)
            require_private_bindings(bundle.manifest, observed)
            _output(bundle_id=bundle.manifest.bundle_id, status="private_verified_local")
        elif args.verb == "copy-onedrive":
            path = copy_to_onedrive(bundle, resolve_personal_onedrive_root(Path(args.onedrive_root)))
            _output(bundle_id=bundle.manifest.bundle_id, copy_path=str(path), status="copy_pending")
        elif args.verb == "record-uploaded":
            evidence = hashlib.sha256(Path(args.evidence_file).read_bytes()).hexdigest()
            uploaded_paths = []
            for component in bundle.manifest.components:
                receipt = Receipt.new(
                    bundle_id=bundle.manifest.bundle_id, component_id=component.id,
                    manifest_sha256=bundle.manifest_sha256,
                    device_id=component.device_id, phase="uploaded", result="passed",
                    evidence_hash=evidence, machine_id=platform.node(),
                )
                uploaded_paths.append(str(append_receipt(bundle.root, receipt, Path(args.signing_key))))
            _output(bundle_id=bundle.manifest.bundle_id, receipts=uploaded_paths, status="uploaded_attested")
        elif args.verb == "import-receipt":
            path = import_receipt(bundle.root, Path(args.receipt), bundle.trusted_key)
            _output(bundle_id=bundle.manifest.bundle_id, receipt=str(path), status="receipt_imported")
        elif args.verb == "record-restore":
            restore_component = next((item for item in bundle.manifest.components if item.id == args.component), None)
            if restore_component is None or restore_component.device_id != args.device:
                raise ValueError("component/device identity does not match bundle")
            evidence = hashlib.sha256(Path(args.evidence_file).read_bytes()).hexdigest()
            receipt = Receipt.new(
                bundle_id=bundle.manifest.bundle_id, component_id=args.component,
                manifest_sha256=bundle.manifest_sha256,
                device_id=args.device, phase="restore_tested", result=args.result,
                evidence_hash=evidence, machine_id=platform.node(),
            )
            path = append_receipt(bundle.root, receipt, Path(args.signing_key))
            _output(bundle_id=bundle.manifest.bundle_id, receipt=str(path), status="restore_evidence_recorded")
        elif args.verb == "status":
            receipts = [
                verify_receipt(path, bundle.trusted_key)
                for path in sorted((bundle.root / "receipts").glob("*.json"))
            ]
            grades = {
                component.id: grade_component(
                    bundle, receipts, component.id, component.device_id
                ) for component in bundle.manifest.components
            }
            _output(bundle_id=bundle.manifest.bundle_id, grades=grades)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
