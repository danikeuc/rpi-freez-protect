"""Purely local selection of verified recovery-bundle components."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from .manifest import PRIVATE_KINDS, required_components, resolve_member
from .receipts import VerifiedReceipt, grade_component, verify_receipt
from .verify import VerifiedBundle

_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
_PI_COMPONENTS = frozenset({"pi_freeze", "pi_light"})


@dataclass(frozen=True)
class TargetSpec:
    component_id: str
    label: str
    hardware_model: str


@dataclass(frozen=True)
class InstallPlan:
    bundle_id: str
    manifest_sha256: str
    receipt_set_sha256: str
    functions: tuple[str, ...]
    targets: dict[str, TargetSpec]
    include_gen4: bool
    components: tuple[dict[str, object], ...]
    public_artifacts: tuple[dict[str, object], ...]
    private_kinds: tuple[str, ...]

    def to_document(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "status": "offline_prepared",
            "bundle_id": self.bundle_id,
            "manifest_sha256": self.manifest_sha256,
            "receipt_set_sha256": self.receipt_set_sha256,
            "selected_functions": list(self.functions),
            "components": [dict(item) for item in self.components],
            "public_artifacts": [dict(item) for item in self.public_artifacts],
            "private_kinds": list(self.private_kinds),
        }


def _receipts(bundle: VerifiedBundle) -> tuple[str, list[VerifiedReceipt]]:
    receipt_root = resolve_member(bundle.root, "receipts")
    digest = hashlib.sha256()
    verified = []
    for path in sorted(receipt_root.iterdir(), key=lambda item: item.name):
        resolve_member(bundle.root, f"receipts/{path.name}")
        raw = path.read_bytes()
        digest.update(path.name.encode("utf-8") + b"\0" + hashlib.sha256(raw).digest())
        verified.append(verify_receipt(path, bundle.trusted_key))
    return digest.hexdigest(), verified


def build_install_plan(
    bundle: VerifiedBundle, functions: tuple[str, ...], targets: dict[str, TargetSpec],
    *, include_gen4: bool = False,
) -> InstallPlan:
    """Resolve a selected offline recovery without observing a replacement device."""
    if not functions or len(set(functions)) != len(functions):
        raise ValueError("invalid function selection")
    if set(functions) - set(bundle.manifest.functions):
        raise ValueError("function is absent from signed bundle")
    selected = {
        component for function in functions
        for component in required_components(bundle.manifest.schema_version, function)
    }
    if include_gen4:
        selected.add("gen4_28ct")
    by_id = {component.id: component for component in bundle.manifest.components}
    if selected - by_id.keys():
        raise ValueError("selected component is absent from signed bundle")
    if set(targets) != selected:
        raise ValueError("target descriptions do not match selected components")
    by_label: dict[str, list[TargetSpec]] = {}
    for component_id in selected:
        target = targets[component_id]
        component = by_id[component_id]
        if target.component_id != component_id or not _LABEL.fullmatch(target.label):
            raise ValueError("invalid target label or component")
        if target.hardware_model != component.hardware_model:
            raise ValueError("target model does not match signed source model")
        by_label.setdefault(target.label.casefold(), []).append(target)
    for group in by_label.values():
        if len(group) > 1 and (
            len(group) != 2 or {target.component_id for target in group} != _PI_COMPONENTS
            or len({target.hardware_model for target in group}) != 1
        ):
            raise ValueError("target label collides across incompatible components")

    receipt_fingerprint, receipts = _receipts(bundle)
    component_documents: list[dict[str, object]] = []
    for component_id in sorted(selected):
        component = by_id[component_id]
        target = targets[component_id]
        component_documents.append({
            "id": component_id,
            "source_device_id": component.device_id,
            "source_hardware_model": component.hardware_model,
            "source_revision": component.source_revision,
            "source_observed_at": component.observed_at,
            "target_label": target.label,
            "target_hardware_model": target.hardware_model,
            "target_identity": "unverified",
            "grade": grade_component(bundle, receipts, component_id, component.device_id),
        })
    artifact_documents: list[dict[str, object]] = []
    for item in sorted(
        (artifact for artifact in bundle.manifest.public_artifacts if artifact.component_id in selected),
        key=lambda item: (item.component_id, item.kind, item.path),
    ):
        artifact_documents.append({
            "component_id": item.component_id, "kind": item.kind, "path": item.path,
            "size": item.size, "sha256": item.sha256,
        })
    private_kinds = tuple(sorted({
        kind for component_id in selected for kind in by_id[component_id].artifact_kinds
        if kind in PRIVATE_KINDS
    }))
    return InstallPlan(
        bundle.manifest.bundle_id, bundle.manifest_sha256, receipt_fingerprint,
        tuple(sorted(functions)), dict(targets), include_gen4,
        tuple(component_documents), tuple(artifact_documents), private_kinds,
    )
