"""Prepare an atomic, public-only handoff from a verified recovery bundle."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

from .crypto import verify_private
from .install_plan import InstallPlan, build_install_plan
from .install_runbook import render_instructions
from .manifest import canonical_json, require_private_bindings, resolve_member
from .verify import VerifiedBundle, verify_bundle


def _check_output(bundle_root: Path, output: Path) -> tuple[Path, Path]:
    parent = output.parent
    if not output.name or output.name in {".", ".."} or output.exists() or output.is_symlink():
        raise ValueError("output already exists or is invalid")
    if not parent.is_dir() or parent.is_symlink() or (
        hasattr(parent, "is_junction") and parent.is_junction()
    ) or parent.resolve() != parent.absolute():
        raise ValueError("output parent must be an existing real directory")
    source = bundle_root.resolve()
    destination = output.absolute()
    if destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError("output overlaps source bundle")
    return parent, destination


def _copy_verified(source: Path, target: Path, size: int, expected_hash: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    digest = hashlib.sha256()
    copied_size = 0
    with target.open("rb") as member:
        for chunk in iter(lambda: member.read(1024 * 1024), b""):
            digest.update(chunk)
            copied_size += len(chunk)
    if copied_size != size or digest.hexdigest() != expected_hash:
        raise ValueError("copied public artifact hash mismatch")


def prepare_install_package(
    bundle: VerifiedBundle, plan: InstallPlan, output: Path, age_exe: Path | None,
    *, temporary_root: Path | None = None,
) -> Path:
    """Publish selected public bytes only after final source and receipt checks."""
    parent, destination = _check_output(bundle.root, output)
    current = verify_bundle(bundle.root, bundle.trusted_key)
    if build_install_plan(current, plan.functions, plan.targets, include_gen4=plan.include_gen4).to_document() != plan.to_document():
        raise ValueError("source or receipt selection changed")
    if plan.private_kinds:
        if age_exe is None:
            raise ValueError("age executable required for private verification")
        if temporary_root is None or not temporary_root.is_dir() or temporary_root.is_symlink():
            raise ValueError("secure scratch required for private verification")
        observed = verify_private(
            resolve_member(bundle.root, "private.age"), age_exe, temporary_root=temporary_root,
        )
        require_private_bindings(bundle.manifest, observed)

    stage = Path(tempfile.mkdtemp(prefix=f".{output.name}-", suffix=".tmp", dir=parent))
    try:
        for artifact in plan.public_artifacts:
            path = artifact["path"]
            size = artifact["size"]
            digest = artifact["sha256"]
            if not isinstance(path, str) or type(size) is not int or not isinstance(digest, str):
                raise ValueError("invalid selected artifact")
            source = resolve_member(bundle.root, f"public/{path}")
            target = resolve_member(stage, f"public/{path}")
            _copy_verified(source, target, size, digest)

        current = verify_bundle(bundle.root, bundle.trusted_key)
        fresh_plan = build_install_plan(current, plan.functions, plan.targets, include_gen4=plan.include_gen4)
        if fresh_plan.to_document() != plan.to_document():
            raise ValueError("source or receipt selection changed")
        (stage / "plan.json").write_bytes(canonical_json(fresh_plan.to_document()))
        (stage / "README.md").write_text(render_instructions(fresh_plan), encoding="utf-8")
        if destination.exists() or destination.is_symlink():
            raise ValueError("output already exists")
        stage.rename(destination)
        return destination
    finally:
        if stage.exists():
            shutil.rmtree(stage)
