"""Strict, versioned metadata for offline recovery bundles."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

PRIVATE_KINDS = frozenset({
    "nvs", "full_flash", "environment", "database", "token", "bridge_data", "bridge_image",
    "hub_database", "weather_identity", "node_red_state", "light_environment",
    "light_database", "light_role_tokens", "light_tls", "adapter_environment",
})
COMPONENT_KINDS = {
    "pi_freeze": frozenset({"hub", "paired_daemon", "node_red", "gateway", "environment"}),
    "pi_light": frozenset({"light_controller", "light_driver", "camera_integration"}),
    "roon_bridge": frozenset({"bridge_image", "compose", "bridge_data"}),
    "waveshare_dial": frozenset({"app", "nvs"}),
    "gen4_28ct": frozenset({"app"}),
}
FUNCTION_COMPONENTS = {
    "freeze": frozenset({"pi_freeze"}),
    "light": frozenset({"pi_light"}),
    "roon": frozenset({"roon_bridge", "waveshare_dial"}),
}
V2_COMPONENT_KINDS = {
    **COMPONENT_KINDS,
    "pi_freeze": COMPONENT_KINDS["pi_freeze"] | frozenset({
        "hub_database", "weather_identity", "node_red_state",
    }),
    "pi_light": COMPONENT_KINDS["pi_light"] | frozenset({
        "light_environment", "light_database", "light_role_tokens", "light_tls",
    }),
    "camera_adapter_vm": frozenset({"camera_adapter", "adapter_environment"}),
}
V2_FUNCTION_COMPONENTS = {
    **FUNCTION_COMPONENTS,
    "light": frozenset({"pi_light", "camera_adapter_vm"}),
}
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")


@dataclass(frozen=True)
class Component:
    id: str
    device_id: str
    hardware_model: str
    source_revision: str
    capture_method: str
    observed_at: str
    artifact_kinds: tuple[str, ...]
    required_private_kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class Artifact:
    component_id: str
    kind: str
    path: str
    size: int
    sha256: str
    classification: str | None = None


@dataclass(frozen=True)
class Archive:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class BundleDraft:
    schema_version: int
    bundle_id: str
    created_at: str
    functions: tuple[str, ...]
    components: tuple[Component, ...]
    artifacts: tuple[Artifact, ...]


@dataclass(frozen=True)
class Manifest:
    schema_version: int
    bundle_id: str
    created_at: str
    functions: tuple[str, ...]
    components: tuple[Component, ...]
    public_artifacts: tuple[Artifact, ...]
    private_archive: Archive | None


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _fields(value: Any, required: set[str], optional: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(value, dict) or required - value.keys() or value.keys() - required - (optional or set()):
        raise ValueError("invalid metadata fields")
    return value


def _nonempty(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError(f"invalid {label}")
    return value


def _safe_name(name: str) -> str:
    _nonempty(name, "path")
    if name.startswith("/") or "\\" in name or ":" in name:
        raise ValueError("unsafe member path")
    parts = name.split("/")
    if any(part in {"", ".", ".."} or PureWindowsPath(part).is_reserved() for part in parts):
        raise ValueError("unsafe member path")
    if any(part.endswith((".", " ")) or any(ord(char) < 32 for char in part) for part in parts):
        raise ValueError("unsafe member path")
    return name


def resolve_member(root: Path, name: str) -> Path:
    """Resolve a staged relative member without following existing links or junctions."""
    _safe_name(name)
    root = root.absolute()
    if root.is_symlink() or (hasattr(root, "is_junction") and root.is_junction()):
        raise ValueError("linked root")
    candidate = root
    for part in name.split("/"):
        candidate = candidate / part
        if candidate.is_symlink() or (hasattr(candidate, "is_junction") and candidate.is_junction()):
            raise ValueError("linked member")
    if not candidate.is_relative_to(root):
        raise ValueError("member outside root")
    return candidate


def required_components(version: int, function: str) -> frozenset[str]:
    table = FUNCTION_COMPONENTS if version == 1 else V2_FUNCTION_COMPONENTS if version == 2 else None
    if table is None or function not in table:
        raise ValueError("invalid version or function")
    return table[function]


def _component_kinds(version: int) -> dict[str, frozenset[str]]:
    return COMPONENT_KINDS if version == 1 else V2_COMPONENT_KINDS


def _parse_common(value: dict[str, Any]) -> tuple[int, str, str, tuple[str, ...], tuple[Component, ...]]:
    version = value["schema_version"]
    if type(version) is not int or version not in (1, 2):
        raise ValueError("unsupported schema version")
    bundle_id = _nonempty(value["bundle_id"], "bundle ID")
    if not _ID.fullmatch(bundle_id):
        raise ValueError("invalid bundle ID")
    created_at = _nonempty(value["created_at"], "creation time")
    functions_raw = value["functions"]
    if not isinstance(functions_raw, list) or not functions_raw or any(
        function not in FUNCTION_COMPONENTS for function in functions_raw
    ) or len(set(functions_raw)) != len(functions_raw):
        raise ValueError("invalid function selection")
    components_raw = value["components"]
    if not isinstance(components_raw, list) or not components_raw:
        raise ValueError("missing components")
    components = []
    for raw in components_raw:
        required = {"id", "device_id", "hardware_model", "source_revision", "capture_method", "observed_at", "artifact_kinds"}
        if version == 2:
            required.add("required_private_kinds")
        _fields(raw, required)
        component_id = _nonempty(raw["id"], "component ID")
        kinds_for_version = _component_kinds(version)
        if component_id not in kinds_for_version:
            raise ValueError("unknown component")
        kinds = raw["artifact_kinds"]
        if not isinstance(kinds, list) or not kinds or any(not isinstance(kind, str) for kind in kinds) or len(set(kinds)) != len(kinds):
            raise ValueError("invalid artifact kinds")
        if set(kinds) - kinds_for_version[component_id]:
            raise ValueError("unknown component artifact kind")
        if version == 2 and set(kinds) != kinds_for_version[component_id]:
            raise ValueError("incomplete v2 component inventory")
        private = raw["required_private_kinds"] if version == 2 else []
        if (not isinstance(private, list) or any(not isinstance(kind, str) for kind in private)
                or len(set(private)) != len(private)
                or (version == 2 and set(private) != (kinds_for_version[component_id] & PRIVATE_KINDS))):
            raise ValueError("invalid required private kinds")
        components.append(Component(
            component_id, _nonempty(raw["device_id"], "device ID"),
            _nonempty(raw["hardware_model"], "hardware model"),
            _nonempty(raw["source_revision"], "source revision"),
            _nonempty(raw["capture_method"], "capture method"),
            _nonempty(raw["observed_at"], "observation time"), tuple(kinds), tuple(private),
        ))
    if len({component.id for component in components}) != len(components):
        raise ValueError("duplicate component")
    return version, bundle_id, created_at, tuple(functions_raw), tuple(components)


def _parse_artifacts(raws: Any, *, draft: bool) -> tuple[Artifact, ...]:
    if not isinstance(raws, list):
        raise TypeError("invalid artifacts")
    artifacts = []
    paths: set[str] = set()
    for raw in raws:
        _fields(raw, {"component_id", "kind", "path", "size", "sha256"} | ({"classification"} if draft else set()))
        path = _safe_name(raw["path"])
        if path.casefold() in paths:
            raise ValueError("duplicate artifact path")
        paths.add(path.casefold())
        kind = _nonempty(raw["kind"], "artifact kind")
        classification = raw["classification"] if draft else None
        if draft and classification not in {"public", "private"}:
            raise ValueError("unclassified artifact")
        if kind in PRIVATE_KINDS and classification == "public":
            raise ValueError("secret-bearing artifact must be private")
        if kind == "docker_image" and classification == "public":
            raise ValueError("Docker image requires private classification or verified provenance")
        size = raw["size"]
        digest = raw["sha256"]
        if type(size) is not int or size < 0 or not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise ValueError("invalid artifact size or hash")
        artifacts.append(Artifact(_nonempty(raw["component_id"], "component ID"), kind, path, size, digest, classification))
    return tuple(artifacts)


def _load(raw: bytes, *, canonical: bool) -> dict[str, Any]:
    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON field")
            result[key] = value
        return result

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise TypeError("metadata must be an object")
    if canonical and canonical_json(value) != raw:
        raise ValueError("manifest is not canonical JSON")
    return value


def parse_draft(raw: bytes) -> BundleDraft:
    value = _load(raw, canonical=False)
    _fields(value, {"schema_version", "bundle_id", "created_at", "functions", "components", "artifacts"})
    common = _parse_common(value)
    artifacts = _parse_artifacts(value["artifacts"], draft=True)
    _validate_artifact_mapping(common[4], artifacts)
    for component in common[4]:
        actual = {item.kind for item in artifacts if item.component_id == component.id}
        missing = set(component.artifact_kinds) - actual
        if missing:
            raise ValueError(f"missing staged artifact {min(missing)}")
    return BundleDraft(*common, artifacts)


def parse_manifest(raw: bytes) -> Manifest:
    value = _load(raw, canonical=True)
    _fields(value, {"schema_version", "bundle_id", "created_at", "functions", "components", "public_artifacts", "private_archive"})
    common = _parse_common(value)
    public = _parse_artifacts(value["public_artifacts"], draft=False)
    _validate_artifact_mapping(common[4], public, allow_private=True)
    archive_raw = value["private_archive"]
    archive = None
    if archive_raw is not None:
        _fields(archive_raw, {"path", "size", "sha256"})
        path = _safe_name(archive_raw["path"])
        if path != "private.age" or path.casefold() in {item.path.casefold() for item in public}:
            raise ValueError("invalid private archive path")
        size, digest = archive_raw["size"], archive_raw["sha256"]
        if type(size) is not int or size < 0 or not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise ValueError("invalid private archive metadata")
        archive = Archive(path, size, digest)
    return Manifest(*common, public, archive)


def _validate_artifact_mapping(components: tuple[Component, ...], artifacts: tuple[Artifact, ...], *, allow_private: bool = False) -> None:
    by_id = {component.id: component for component in components}
    for artifact in artifacts:
        component = by_id.get(artifact.component_id)
        if component is None or artifact.kind not in component.artifact_kinds:
            raise ValueError(f"artifact {artifact.kind} does not match component inventory")
        if allow_private and artifact.kind in PRIVATE_KINDS:
            raise ValueError("plaintext private metadata in manifest")


def validate_selection(manifest: Manifest) -> None:
    by_id = {component.id: component for component in manifest.components}
    for function in manifest.functions:
        for component_id in required_components(manifest.schema_version, function):
            component = by_id.get(component_id)
            if component is None:
                raise ValueError(f"missing required component {component_id}")
            missing = _component_kinds(manifest.schema_version)[component_id] - set(component.artifact_kinds)
            if missing:
                raise ValueError(f"missing required artifact kind {min(missing)}")
    for component in manifest.components:
        actual = {artifact.kind for artifact in manifest.public_artifacts if artifact.component_id == component.id}
        missing_public = (_component_kinds(manifest.schema_version)[component.id] - PRIVATE_KINDS) - actual
        if missing_public:
            raise ValueError(f"missing public artifact {min(missing_public)}")
    if any(set(component.artifact_kinds) & PRIVATE_KINDS for component in manifest.components) and manifest.private_archive is None:
        raise ValueError("missing private archive")


def require_private_bindings(manifest: Manifest, observed: frozenset[tuple[str, str]]) -> None:
    """Match the decrypted v2 index to signed component/kind requirements."""
    if manifest.schema_version == 1:
        return
    required = frozenset(
        (component.id, kind)
        for component in manifest.components
        for kind in component.required_private_kinds
    )
    if observed != required:
        raise ValueError("private bindings do not match signed manifest")
