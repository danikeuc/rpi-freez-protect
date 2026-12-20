"""Create immutable signed recovery bundle cores from staged, hashed inputs."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path

from .crypto import encrypt_private, sign_bytes
from .manifest import (
    Artifact,
    BundleDraft,
    canonical_json,
    parse_manifest,
    resolve_member,
    validate_selection,
)


def _hash(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _checked_source(staging: Path, name: str, expected: tuple[int, str]) -> Path:
    source = resolve_member(staging, name)
    if not source.is_file():
        raise ValueError("missing source artifact")
    if _hash(source) != expected:
        raise ValueError("source artifact changed since capture")
    return source


def _copy_checked(staging: Path, target_root: Path, artifact: Artifact) -> None:
    source = _checked_source(staging, artifact.path, (artifact.size, artifact.sha256))
    target = resolve_member(target_root, artifact.path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reader, target.open("xb") as writer:
        shutil.copyfileobj(reader, writer, 1024 * 1024)
        writer.flush()
        os.fsync(writer.fileno())
    if _hash(target) != (artifact.size, artifact.sha256):
        raise ValueError("source artifact changed during copy")


def seal_bundle(
    staging: Path, destination: Path, draft: BundleDraft, age_exe: Path, signing_key: Path
) -> Path:
    """Seal one new bundle; never overwrite an existing destination."""
    if destination.exists():
        raise FileExistsError("bundle destination already exists")
    for artifact in draft.artifacts:
        _checked_source(staging, artifact.path, (artifact.size, artifact.sha256))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix="recovery-staged-private-", dir=staging.parent) as private_temp,
        tempfile.TemporaryDirectory(prefix=".recovery-bundle-", dir=destination.parent) as temporary,
    ):
            output = Path(temporary)
            private_root = Path(private_temp)
            public = []
            private_count = 0
            private_bindings: dict[str, tuple[str, str]] = {}
            for artifact in draft.artifacts:
                if artifact.classification == "public":
                    _copy_checked(staging, output / "public", artifact)
                    public.append({
                        "component_id": artifact.component_id,
                        "kind": artifact.kind,
                        "path": artifact.path,
                        "size": artifact.size,
                        "sha256": artifact.sha256,
                    })
                elif artifact.classification == "private":
                    _copy_checked(staging, private_root, artifact)
                    private_count += 1
                    private_bindings[artifact.path] = (artifact.component_id, artifact.kind)
                else:
                    raise ValueError("unclassified artifact")
            archive = None
            if private_count:
                archive_path = output / "private.age"
                if draft.schema_version == 2:
                    encrypt_private(private_root, archive_path, age_exe, bindings=private_bindings)
                else:
                    encrypt_private(private_root, archive_path, age_exe)
                size, digest = _hash(archive_path)
                archive = {"path": "private.age", "size": size, "sha256": digest}
            manifest_data = {
                "schema_version": draft.schema_version,
                "bundle_id": draft.bundle_id,
                "created_at": draft.created_at,
                "functions": list(draft.functions),
                "components": [
                    asdict(component) if draft.schema_version == 2 else {
                        key: value for key, value in asdict(component).items()
                        if key != "required_private_kinds"
                    }
                    for component in draft.components
                ],
                "public_artifacts": public,
                "private_archive": archive,
            }
            manifest_bytes = canonical_json(manifest_data)
            validate_selection(parse_manifest(manifest_bytes))
            (output / "manifest.json").write_bytes(manifest_bytes)
            (output / "manifest.sig").write_bytes(sign_bytes(manifest_bytes, signing_key))
            (output / "receipts").mkdir()
            if destination.exists():
                raise FileExistsError("bundle destination already exists")
            output.rename(destination)
    return destination
