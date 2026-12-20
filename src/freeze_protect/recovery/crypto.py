"""Interactive encryption and Ed25519 signing for recovery bundles."""

from __future__ import annotations

import getpass
import hashlib
import json
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .manifest import canonical_json, resolve_member

AGE_VERSION = "v1.3.2"


class PrivateEntry(TypedDict):
    path: str
    size: int
    sha256: str


class PrivateBoundEntry(PrivateEntry):
    component_id: str
    kind: str


@dataclass(frozen=True)
class PrivateMember:
    path: str
    size: int
    sha256: str
    component_id: str | None
    kind: str | None


def _require_age(age_exe: Path) -> None:
    result = subprocess.run(
        [str(age_exe), "--version"], capture_output=True, text=True, check=False
    )
    if result.returncode != 0 or AGE_VERSION not in result.stdout:
        raise ValueError(f"age {AGE_VERSION} is required")


def _digest(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def encrypt_private(
    source_dir: Path, output: Path, age_exe: Path,
    *, bindings: Mapping[str, tuple[str, str]] | None = None,
) -> None:
    """Tar private files with an encrypted index, then prompt via age's terminal."""
    _require_age(age_exe)
    if output.exists():
        raise FileExistsError("private archive already exists")
    files = sorted(path for path in source_dir.rglob("*") if path.is_file())
    index: list[PrivateEntry | PrivateBoundEntry] = []
    names = {path.relative_to(source_dir).as_posix() for path in files}
    if bindings is not None and set(bindings) != names:
        raise ValueError("private bindings do not match source members")
    for path in files:
        name = path.relative_to(source_dir).as_posix()
        if name == "index.json":
            raise ValueError("reserved private member name")
        resolve_member(source_dir, name)
        size, digest = _digest(path)
        entry: PrivateEntry | PrivateBoundEntry
        if bindings is None:
            entry = {"path": name, "size": size, "sha256": digest}
        else:
            component_id, kind = bindings[name]
            if not component_id or not kind:
                raise ValueError("invalid private binding")
            entry = {
                "path": name, "size": size, "sha256": digest,
                "component_id": component_id, "kind": kind,
            }
        index.append(entry)
    if not index:
        raise ValueError("no private files to encrypt")
    # The tar is plaintext: keep it on the same protected volume as the source.
    with tempfile.TemporaryDirectory(prefix="recovery-private-", dir=source_dir) as temporary:
        tar_path = Path(temporary) / "payload.tar"
        index_path = Path(temporary) / "index.json"
        index_path.write_bytes(canonical_json(index))
        with tarfile.open(tar_path, "w", format=tarfile.PAX_FORMAT) as archive:
            archive.add(index_path, arcname="index.json", recursive=False)
            for item in index:
                source = resolve_member(source_dir, item["path"])
                if _digest(source) != (item["size"], item["sha256"]):
                    raise ValueError("private source changed during encryption")
                archive.add(source, arcname=item["path"], recursive=False)
        # age reads the passphrase from its own terminal; no pipe, argument, or env secret.
        result = subprocess.run(
            [str(age_exe), "-p", "-o", str(output), str(tar_path)], check=False
        )
        if result.returncode != 0:
            output.unlink(missing_ok=True)
            raise ValueError("private encryption failed")


def inspect_private(
    archive: Path, age_exe: Path, *, temporary_root: Path,
    extract_to: Path | None = None,
) -> tuple[PrivateMember, ...]:
    """Decrypt once, validate all members, optionally extract into a private stage."""
    _require_age(age_exe)
    if extract_to is not None and (
        extract_to.exists() or extract_to.is_symlink() or not extract_to.parent.is_dir()
    ):
        raise ValueError("invalid private extraction target")
    if not temporary_root.is_dir() or temporary_root.is_symlink():
        raise ValueError("invalid private temporary root")
    with tempfile.TemporaryDirectory(prefix="recovery-private-check-", dir=temporary_root) as temporary:
        tar_path = Path(temporary) / "payload.tar"
        result = subprocess.run(
            [str(age_exe), "-d", "-o", str(tar_path), str(archive)], check=False
        )
        if result.returncode != 0:
            raise ValueError("private decryption failed")
        with tarfile.open(tar_path, "r") as payload:
            members = payload.getmembers()
            if any(not member.isfile() for member in members):
                raise ValueError("private archive contains non-file member")
            names = [member.name for member in members]
            if len(names) != len({name.casefold() for name in names}) or names.count("index.json") != 1:
                raise ValueError("duplicate private member")
            for name in names:
                resolve_member(Path(temporary), name)
            index_file = payload.extractfile("index.json")
            if index_file is None:
                raise ValueError("missing private index")
            if payload.getmember("index.json").size > 1024 * 1024:
                raise ValueError("private index exceeds size limit")
            index = json.loads(index_file.read(1024 * 1024 + 1))
            if not isinstance(index, list) or len(index) != len(names) - 1:
                raise ValueError("invalid private index")
            indexed: set[str] = set()
            entries: list[PrivateMember] = []
            bound_count = 0
            for item in index:
                if not isinstance(item, dict) or set(item) not in (
                    {"path", "size", "sha256"},
                    {"path", "size", "sha256", "component_id", "kind"},
                ):
                    raise ValueError("invalid private index entry")
                if "component_id" in item:
                    component_id, kind = item["component_id"], item["kind"]
                    if not isinstance(component_id, str) or not component_id or not isinstance(kind, str) or not kind:
                        raise ValueError("invalid private binding")
                    bound_count += 1
                name = item["path"]
                resolve_member(Path(temporary), name)
                if name == "index.json" or name in indexed:
                    raise ValueError("duplicate private index entry")
                indexed.add(name)
                member = payload.getmember(name)
                source = payload.extractfile(member)
                if source is None:
                    raise ValueError("missing private member")
                digest = hashlib.sha256()
                size = 0
                while chunk := source.read(1024 * 1024):
                    size += len(chunk)
                    digest.update(chunk)
                if size != item["size"] or digest.hexdigest() != item["sha256"]:
                    raise ValueError("private member hash mismatch")
                entries.append(PrivateMember(
                    name, size, digest.hexdigest(), item.get("component_id"), item.get("kind"),
                ))
            if indexed != set(names) - {"index.json"}:
                raise ValueError("private index/member mismatch")
            if bound_count not in (0, len(index)):
                raise ValueError("mixed private index bindings")
            if extract_to is not None:
                extract_to.mkdir(mode=0o700)
                try:
                    for entry in entries:
                        target = resolve_member(extract_to, entry.path)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        stream = payload.extractfile(entry.path)
                        if stream is None:
                            raise ValueError("missing private member")
                        with stream, target.open("xb") as output:
                            shutil.copyfileobj(stream, output, 1024 * 1024)
                        if _digest(target) != (entry.size, entry.sha256):
                            raise ValueError("private extraction hash mismatch")
                except Exception:
                    shutil.rmtree(extract_to)
                    raise
            return tuple(entries)


def verify_private(
    archive: Path, age_exe: Path, *, temporary_root: Path,
) -> frozenset[tuple[str, str]]:
    """Interactively decrypt and validate every member without extracting it."""
    entries = inspect_private(archive, age_exe, temporary_root=temporary_root)
    return frozenset((entry.component_id, entry.kind) for entry in entries
                     if entry.component_id is not None and entry.kind is not None)


def _load_signing_key(path: Path) -> Ed25519PrivateKey:
    password = getpass.getpass("Signing key passphrase: ").encode("utf-8")
    key = serialization.load_pem_private_key(path.read_bytes(), password=password)
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError("signing key is not Ed25519")
    return key


def sign_bytes(payload: bytes, signing_key: Path) -> bytes:
    return _load_signing_key(signing_key).sign(payload)


def sign_for_manifest(
    payload: bytes, manifest_bytes: bytes, manifest_signature: bytes, signing_key: Path
) -> bytes:
    """Refuse to sign a receipt with a key other than the manifest signer."""
    key = _load_signing_key(signing_key)
    if key.sign(manifest_bytes) != manifest_signature:
        raise ValueError("signing key does not match bundle manifest")
    return key.sign(payload)


def verify_signature(manifest_bytes: bytes, signature: bytes, trusted_key: bytes) -> None:
    if len(trusted_key) != 32 or len(signature) != 64:
        raise ValueError("invalid Ed25519 key or signature size")
    try:
        Ed25519PublicKey.from_public_bytes(trusted_key).verify(signature, manifest_bytes)
    except InvalidSignature as exc:
        raise ValueError("signature verification failed") from exc
