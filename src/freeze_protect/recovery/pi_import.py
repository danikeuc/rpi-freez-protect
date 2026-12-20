"""Verify and locally stage an encrypted Pi capsule on a Windows workstation."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .crypto import PrivateMember, inspect_private
from .manifest import (
    Manifest,
    canonical_json,
    parse_draft,
    parse_manifest,
    require_private_bindings,
    resolve_member,
    validate_selection,
)


@dataclass(frozen=True)
class VerifiedPiCapsule:
    root: Path
    secure_scratch: Path
    index: dict[str, Any] = field(repr=False)
    manifest: Manifest = field(repr=False)
    index_sha256: str


def _digest(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate capsule field")
        result[key] = value
    return result


def _check_root(root: Path) -> None:
    if (not root.is_dir() or root.is_symlink()
            or (hasattr(root, "is_junction") and root.is_junction())):
        raise ValueError("invalid capsule root")
    if {item.name for item in root.iterdir()} != {"index.json", "private.age", "public"}:
        raise ValueError("unexpected capsule root member")


def _outer(capsule: Path) -> tuple[dict[str, Any], Manifest, str]:
    _check_root(capsule)
    index_path = resolve_member(capsule, "index.json")
    if not index_path.is_file() or index_path.stat().st_size > 1024 * 1024:
        raise ValueError("invalid capsule index")
    raw = index_path.read_bytes()
    index = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    if not isinstance(index, dict) or canonical_json(index) != raw or set(index) != {
        "schema_version", "capsule_id", "captured_at", "status", "functions",
        "incomplete_functions", "identity", "components", "public_artifacts",
        "private_kinds", "private_archive",
    } or index["schema_version"] != 1 or index["status"] != "captured_local":
        raise ValueError("invalid capsule index fields")
    if index["functions"] != ["freeze"] or index["incomplete_functions"] not in ([], ["light"]):
        raise ValueError("invalid capsule function state")
    identity = index["identity"]
    if not isinstance(identity, dict) or set(identity) != {
        "model", "os_id", "kernel", "machine_id_hash",
    } or identity["os_id"] != "dietpi" or not str(identity["model"]).startswith("Raspberry Pi 4 Model B"):
        raise ValueError("invalid capsule identity")
    manifest_data = {
        "schema_version": 2, "bundle_id": index["capsule_id"],
        "created_at": index["captured_at"], "functions": index["functions"],
        "components": index["components"],
        "public_artifacts": index["public_artifacts"],
        "private_archive": index["private_archive"],
    }
    manifest = parse_manifest(canonical_json(manifest_data))
    validate_selection(manifest)
    by_id = {component.id for component in manifest.components}
    if by_id - {"pi_freeze", "pi_light"} or (
        ("pi_light" in by_id) != (index["incomplete_functions"] == ["light"])
    ):
        raise ValueError("invalid Pi component state")
    expected_private = sorted(
        f"{component.id}:{kind}" for component in manifest.components
        for kind in component.required_private_kinds
    )
    if index["private_kinds"] != expected_private:
        raise ValueError("private kind index disagrees with components")
    expected_files: set[Path] = set()
    for artifact in manifest.public_artifacts:
        path = resolve_member(capsule, f"public/{artifact.path}")
        if not path.is_file() or _digest(path) != (artifact.size, artifact.sha256):
            raise ValueError("public capsule artifact differs from index")
        expected_files.add(path)
    public_root = resolve_member(capsule, "public")
    observed_files = set()
    for path in public_root.rglob("*"):
        resolve_member(capsule, path.relative_to(capsule).as_posix())
        if path.is_file():
            observed_files.add(path)
        elif not path.is_dir():
            raise ValueError("unsupported public capsule member")
    if observed_files != expected_files:
        raise ValueError("unlisted public capsule member")
    archive = manifest.private_archive
    if archive is None or _digest(resolve_member(capsule, "private.age")) != (archive.size, archive.sha256):
        raise ValueError("private capsule archive differs from index")
    return index, manifest, hashlib.sha256(raw).hexdigest()


def _windows_acl_private(root: Path) -> None:
    """Fail closed unless only the current user, SYSTEM and admins may read scratch."""
    script = r"""
$ErrorActionPreference = 'Stop'
$acl = [System.IO.Directory]::GetAccessControl($env:CODEX_PI_RECOVERY_SCRATCH)
$owner = (New-Object System.Security.Principal.NTAccount($acl.Owner)).Translate([System.Security.Principal.SecurityIdentifier]).Value
$current = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$rules = @($acl.Access | ForEach-Object {
    [PSCustomObject]@{
        sid = $_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value
        type = $_.AccessControlType.ToString()
    }
})
[PSCustomObject]@{owner=$owner; current=$current; rules=$rules} | ConvertTo-Json -Compress -Depth 4
"""
    environment = os.environ.copy()
    environment["CODEX_PI_RECOVERY_SCRATCH"] = str(root)
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=15, check=True, env=environment,
    )
    record = json.loads(result.stdout)
    if (not isinstance(record, dict) or record.get("owner") != record.get("current")
            or not isinstance(record.get("rules"), list)):
        raise ValueError("scratch ACL identity is ambiguous")
    allowed = {record["current"], "S-1-5-18", "S-1-5-32-544"}
    current_allowed = False
    for rule in record["rules"]:
        if not isinstance(rule, dict) or set(rule) != {"sid", "type"}:
            raise ValueError("scratch ACL rule is ambiguous")
        if rule["type"] == "Allow":
            if rule["sid"] not in allowed:
                raise ValueError("scratch ACL permits another principal")
            current_allowed |= rule["sid"] == record["current"]
        elif rule["type"] != "Deny":
            raise ValueError("scratch ACL rule is ambiguous")
    if not current_allowed:
        raise ValueError("scratch ACL does not grant the owner access")


def validate_secure_scratch(root: Path, capsule: Path) -> Path:
    if (not root.is_dir() or root.is_symlink()
            or (hasattr(root, "is_junction") and root.is_junction())):
        raise ValueError("invalid encrypted local scratch")
    resolved = root.resolve()
    if resolved.is_relative_to(capsule.resolve()) or capsule.resolve().is_relative_to(resolved):
        raise ValueError("scratch overlaps USB capsule")
    for variable in ("OneDriveConsumer", "OneDriveCommercial", "OneDrive"):
        configured = os.environ.get(variable)
        if configured and resolved.is_relative_to(Path(configured).resolve()):
            raise ValueError("scratch is inside OneDrive")
    if os.name == "nt":
        _windows_acl_private(resolved)
    elif stat.S_IMODE(root.stat().st_mode) & 0o077:
        raise ValueError("scratch is not owner-only")
    return resolved


def _bindings(entries: tuple[PrivateMember, ...]) -> frozenset[tuple[str, str]]:
    if any(entry.component_id is None or entry.kind is None for entry in entries):
        raise ValueError("unbound private member")
    return frozenset((entry.component_id, entry.kind) for entry in entries
                     if entry.component_id is not None and entry.kind is not None)


def _authenticate_core(index: dict[str, Any], entries: tuple[PrivateMember, ...]) -> None:
    expected = hashlib.sha256(canonical_json({
        key: value for key, value in index.items() if key != "private_archive"
    })).hexdigest()
    commitment = [entry for entry in entries if entry.path == "capsule-commitment.json"]
    if (len(commitment) != 1 or commitment[0].component_id != "pi_freeze"
            or commitment[0].kind != "environment" or commitment[0].sha256 != expected):
        raise ValueError("encrypted capsule commitment differs from index")


def verify_pi_capsule(capsule: Path, age_exe: Path, secure_scratch: Path) -> VerifiedPiCapsule:
    """Verify outer hashes and the decrypted index in owner-selected local scratch."""
    try:
        secure = validate_secure_scratch(secure_scratch, capsule)
        index, manifest, index_hash = _outer(capsule)
        entries = inspect_private(
            resolve_member(capsule, "private.age"), age_exe, temporary_root=secure,
        )
        _authenticate_core(index, entries)
        require_private_bindings(manifest, _bindings(entries))
        return VerifiedPiCapsule(capsule, secure, index, manifest, index_hash)
    except Exception as exc:
        raise ValueError("Pi capsule verification failed") from exc


def stage_pi_bundle(capsule: VerifiedPiCapsule, destination: Path, age_exe: Path) -> Path:
    """Publish a fresh v2 draft and staged files under the verified local root."""
    if (destination.parent.resolve() != capsule.secure_scratch or destination.exists()
            or destination.is_symlink()):
        raise ValueError("invalid Pi bundle staging destination")
    stage = Path(tempfile.mkdtemp(prefix="pi-import-", dir=capsule.secure_scratch))
    try:
        index, manifest, index_hash = _outer(capsule.root)
        if index_hash != capsule.index_sha256 or index != capsule.index:
            raise ValueError("capsule index changed after verification")
        private_root = stage / "decrypted"
        entries = inspect_private(
            resolve_member(capsule.root, "private.age"), age_exe,
            extract_to=private_root, temporary_root=capsule.secure_scratch,
        )
        _authenticate_core(index, entries)
        require_private_bindings(manifest, _bindings(entries))
        staging = stage / "staging"
        staging.mkdir(mode=0o700)
        artifacts = []
        for artifact in manifest.public_artifacts:
            source = resolve_member(capsule.root, f"public/{artifact.path}")
            target = resolve_member(staging, artifact.path)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if _digest(target) != (artifact.size, artifact.sha256):
                raise ValueError("public staging copy differs")
            artifacts.append({
                "component_id": artifact.component_id, "kind": artifact.kind,
                "path": artifact.path, "size": artifact.size,
                "sha256": artifact.sha256, "classification": "public",
            })
        for entry in entries:
            if entry.component_id is None or entry.kind is None:
                raise ValueError("unbound private member")
            source = resolve_member(private_root, entry.path)
            target = resolve_member(staging, entry.path)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if _digest(target) != (entry.size, entry.sha256):
                raise ValueError("private staging copy differs")
            artifacts.append({
                "component_id": entry.component_id, "kind": entry.kind,
                "path": entry.path, "size": entry.size, "sha256": entry.sha256,
                "classification": "private",
            })
        draft = {
            "schema_version": 2, "bundle_id": manifest.bundle_id,
            "created_at": manifest.created_at, "functions": list(manifest.functions),
            "components": index["components"], "artifacts": artifacts,
        }
        raw = canonical_json(draft)
        parse_draft(raw)
        (stage / "draft.json").write_bytes(raw)
        shutil.rmtree(private_root)
        if destination.exists():
            raise ValueError("destination appeared during import")
        stage.rename(destination)
        return destination
    except Exception as exc:
        raise ValueError("Pi capsule import failed") from exc
    finally:
        if stage.exists():
            shutil.rmtree(stage)
