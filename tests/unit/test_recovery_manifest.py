import json
import os
from pathlib import Path

import pytest

from freeze_protect.recovery.manifest import (
    parse_draft,
    parse_manifest,
    resolve_member,
    validate_selection,
)


def _component() -> dict[str, object]:
    return {
        "id": "pi_freeze",
        "device_id": "pi-a",
        "hardware_model": "Raspberry Pi 4 Model B Rev 1.1",
        "source_revision": "a" * 40,
        "capture_method": "trusted_console",
        "observed_at": "2026-10-20T12:00:00Z",
        "artifact_kinds": [
            "hub",
            "paired_daemon",
            "node_red",
            "gateway",
            "environment",
        ],
    }


def _draft() -> dict[str, object]:
    kinds = ("hub", "paired_daemon", "node_red", "gateway", "environment")
    return {
        "schema_version": 1,
        "bundle_id": "20261020-000000-test",
        "created_at": "2026-10-20T12:00:00Z",
        "functions": ["freeze"],
        "components": [_component()],
        "artifacts": [
            {
                "component_id": "pi_freeze",
                "kind": kind,
                "path": f"pi/{kind}.bin",
                "classification": "private" if kind == "environment" else "public",
                "size": 3,
                "sha256": "b" * 64,
            }
            for kind in kinds
        ],
    }


def _manifest() -> dict[str, object]:
    draft = _draft()
    return {
        "schema_version": 1,
        "bundle_id": draft["bundle_id"],
        "created_at": draft["created_at"],
        "functions": draft["functions"],
        "components": draft["components"],
        "public_artifacts": [
            {k: v for k, v in artifact.items() if k != "classification"}
            for artifact in draft["artifacts"]
            if artifact["classification"] == "public"
        ],
        "private_archive": {
            "path": "private.age",
            "size": 123,
            "sha256": "c" * 64,
        },
    }


def _canonical(value: dict[str, object]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize(
    "member",
    [
        "../private.age",
        "/etc/passwd",
        "C:/secret.txt",
        r"pi\secret.txt",
        "pi/data:stream",
        "pi/./file",
        "pi//file",
        "CON",
    ],
)
def test_unsafe_member_is_rejected_before_read(tmp_path: Path, member: str) -> None:
    with pytest.raises(ValueError):
        resolve_member(tmp_path, member)


def test_symlink_member_is_rejected_before_read(tmp_path: Path) -> None:
    (tmp_path / "outside").mkdir()
    link = tmp_path / "public"
    try:
        os.symlink(tmp_path / "outside", link, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is not permitted by this Windows host")
    with pytest.raises(ValueError):
        resolve_member(tmp_path, "public/file.bin")


def test_valid_draft_and_manifest_are_parsed() -> None:
    draft = parse_draft(json.dumps(_draft()).encode())
    manifest = parse_manifest(_canonical(_manifest()))
    assert draft.bundle_id == manifest.bundle_id == "20261020-000000-test"
    assert len(draft.artifacts) == 5
    assert len(manifest.public_artifacts) == 4
    validate_selection(manifest)


def test_missing_required_artifact_kind_rejects_freeze_selection() -> None:
    data = _manifest()
    data["components"][0]["artifact_kinds"].remove("gateway")
    with pytest.raises(ValueError, match="gateway"):
        validate_selection(parse_manifest(_canonical(data)))


def test_duplicate_path_with_different_case_is_rejected() -> None:
    data = _manifest()
    duplicate = dict(data["public_artifacts"][0])
    duplicate["path"] = duplicate["path"].upper()
    data["public_artifacts"].append(duplicate)
    with pytest.raises(ValueError, match="duplicate"):
        parse_manifest(_canonical(data))


def test_private_metadata_is_not_allowed_in_public_manifest() -> None:
    data = _manifest()
    data["private_artifacts"] = [{"path": "pi/environment.bin", "sha256": "b" * 64}]
    with pytest.raises(ValueError):
        parse_manifest(_canonical(data))


def test_unknown_schema_version_is_rejected() -> None:
    data = _manifest()
    data["schema_version"] = 3
    with pytest.raises(ValueError, match="schema"):
        parse_manifest(_canonical(data))


def test_noncanonical_manifest_is_rejected() -> None:
    with pytest.raises(ValueError, match="canonical"):
        parse_manifest(json.dumps(_manifest(), indent=2).encode())


def test_duplicate_json_field_is_rejected_in_draft() -> None:
    raw = json.dumps(_draft()).encode()
    raw = raw.replace(b'"schema_version": 1,', b'"schema_version": 1, "schema_version": 1,', 1)
    with pytest.raises(ValueError, match="duplicate"):
        parse_draft(raw)


def test_unknown_artifact_kind_is_rejected() -> None:
    draft = _draft()
    draft["components"][0]["artifact_kinds"].append("unknown_file")
    with pytest.raises(ValueError, match="unknown"):
        parse_draft(json.dumps(draft).encode())
