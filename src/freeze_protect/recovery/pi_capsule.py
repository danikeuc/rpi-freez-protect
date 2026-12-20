"""Export a reviewed Pi capture to an encrypted, USB-portable capsule."""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import re
import shutil
import stat
import tarfile
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from .crypto import encrypt_private
from .manifest import PRIVATE_KINDS, V2_COMPONENT_KINDS, canonical_json, resolve_member
from .pi_snapshot import snapshot_sqlite, snapshot_weather_pair
from .pi_sources import (
    PI_PACKAGE_VENVS,
    PI_SOURCES,
    FileRecord,
    InventoryItem,
    PiSource,
    _fingerprint,
    _reject_link_chain,
    _rooted,
    copy_stable_regular,
    inventory_pi,
)


def _digest(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _public_is_safe(path: Path, *, project_metadata: bool = False) -> bool:
    # This is a rejection filter, never proof that arbitrary bytes are harmless.
    # Unreviewed or ambiguous installed content must stop the capture.
    markers = re.compile(rb"BEGIN (?:OPENSSH )?PRIVATE KEY|(?:SECRET_KEY|WIFI_PASSWORD)=|ghp[_]")
    # The published distribution embeds the README's two literal demo exports.
    # Match the entire pair only in the package metadata. Scan all other bytes.
    demo = (b"\nexport FREEZE_PROTECT_ADMIN_" b"TOKEN='local-admin-token'\n"
            b"export FREEZE_PROTECT_DISPLAY_" b"TOKEN='local-display-token'\n")
    assignments = re.compile(
        rb"(?:[A-Z][A-Z0-9_]*(?:TOKEN|PASSWORD|PASSWD|SECRET(?:_KEY)?|API_KEY|CREDENTIAL)"
        rb"[A-Z0-9_]*[\"']?\s*[:=]\s*[\"']?[^\s\"'$]{2,})"
    )
    headers = re.compile(
        rb"(?i:proxy_set_header)\s+(?i:authorization|x-[a-z0-9_-]*token)\s+"
        rb"[\"']?(?i:bearer|basic)?\s*[^\s\"'$;]{2,}"
    )
    trailing = b""
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            window = trailing + chunk
            if project_metadata:
                window = window.replace(demo, b"\n")
            if markers.search(window) or assignments.search(window) or headers.search(window):
                return False
            trailing = window[-512:]
    return True


def _copy_to_usb(source: Path, staged: Path) -> None:
    shutil.copytree(source, staged)


def _same_tree(source: Path, copied: Path) -> bool:
    left = {item.relative_to(source).as_posix(): _digest(item) for item in source.rglob("*") if item.is_file()}
    right = {item.relative_to(copied).as_posix(): _digest(item) for item in copied.rglob("*") if item.is_file()}
    return left == right


def _package_artifact(root: Path, component_id: str, target: Path) -> FileRecord:
    """Archive exact installed Python bytes named by the service venv's RECORD."""
    if component_id not in PI_PACKAGE_VENVS or target.exists():
        raise ValueError("invalid installed package request")
    venv_root = _rooted(root, PI_PACKAGE_VENVS[component_id]).parent.parent
    sites = list((venv_root / "lib").glob("python*/site-packages"))
    if len(sites) != 1 or not sites[0].is_dir():
        raise ValueError("installed package location is ambiguous")
    site = sites[0]
    distributions = list(site.glob("rpi_freeze_protect-*.dist-info"))
    if len(distributions) != 1 or not distributions[0].is_dir():
        raise ValueError("installed distribution identity is ambiguous")
    dist = distributions[0]
    record_path = dist / "RECORD"
    record_before = _fingerprint(record_path)
    if record_before.size > 2 * 1024 * 1024:
        raise ValueError("installed RECORD is too large")
    with record_path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    if _fingerprint(record_path) != record_before:
        raise ValueError("installed RECORD changed")
    selected: list[tuple[str, Path, FileRecord]] = []
    seen: set[str] = set()
    for row in rows:
        if len(row) != 3:
            raise ValueError("invalid installed RECORD row")
        name, expected_hash, expected_size = row
        if name.startswith("../../../bin/") and name.split("/")[-1] in {
            "recovery-bundle", "recovery-installer", "recovery-pi",
        }:
            continue
        pure = PurePosixPath(name)
        if (not name or name.startswith("/") or "\\" in name or ":" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))):
            raise ValueError("unsafe installed RECORD path")
        if name.casefold() in seen:
            raise ValueError("duplicate installed RECORD path")
        seen.add(name.casefold())
        if not name.startswith(("freeze_protect/", dist.name + "/")):
            continue
        if not (name.endswith(".py") or name in {
            f"{dist.name}/METADATA", f"{dist.name}/WHEEL",
            f"{dist.name}/RECORD", f"{dist.name}/entry_points.txt",
        }):
            continue
        source = site.joinpath(*pure.parts)
        file_record = _fingerprint(source)
        if name != f"{dist.name}/RECORD":
            if not expected_hash.startswith("sha256=") or not expected_size.isdecimal():
                raise ValueError("unverified installed package member")
            encoded = expected_hash.partition("=")[2]
            try:
                expected = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).hex()
            except ValueError as exc:
                raise ValueError("invalid installed package hash") from exc
            if file_record.sha256 != expected or file_record.size != int(expected_size):
                raise ValueError("installed package differs from RECORD")
        selected.append((name, source, file_record))
    if not any(name.startswith("freeze_protect/") and name.endswith(".py") for name, _, _ in selected):
        raise ValueError("installed package has no application code")
    try:
        with tempfile.TemporaryDirectory(prefix="pi-package-", dir=target.parent) as temporary:
            staged = Path(temporary)
            for name, source, verified_record in selected:
                copied = resolve_member(staged, name)
                copied.parent.mkdir(parents=True, exist_ok=True)
                if copy_stable_regular(source, copied) != verified_record:
                    raise ValueError("installed package changed after RECORD verification")
                if not _public_is_safe(copied, project_metadata=name == f"{dist.name}/METADATA"):
                    raise ValueError("installed package requires private classification")
            if _fingerprint(record_path) != record_before:
                raise ValueError("installed RECORD changed during capture")
            with tarfile.open(target, "x", format=tarfile.PAX_FORMAT) as archive:
                for name, _, _ in selected:
                    copied = resolve_member(staged, name)
                    info = tarfile.TarInfo(name)
                    info.size = copied.stat().st_size
                    info.mode = 0o644
                    info.mtime = 0
                    with copied.open("rb") as stream:
                        archive.addfile(info, stream)
        return _fingerprint(target)
    except Exception:
        target.unlink(missing_ok=True)
        raise


def _machine_identity(root: Path) -> str:
    path = root / "etc/machine-id"
    record = _fingerprint(path)
    raw = path.read_bytes().strip()
    if _fingerprint(path) != record or len(raw) < 16:
        raise ValueError("Pi machine identity unavailable")
    return "pi-" + hashlib.sha256(raw).hexdigest()[:24]


def _source_relative(root: Path, source: Path) -> str:
    if not source.is_relative_to(root):
        raise ValueError("source outside Pi root")
    return source.relative_to(root).as_posix()


def _require_private_pi_scratch(scratch: Path) -> None:
    """Only the root-owned Pi system-disk staging directory may hold plaintext."""
    if scratch != Path("/var/lib/pi-recovery-private") or not scratch.is_dir():
        raise ValueError("private Pi scratch must be the reviewed local directory")
    _reject_link_chain(scratch)
    identity = scratch.stat()
    if (identity.st_uid != 0 or stat.S_IMODE(identity.st_mode) & 0o077
            or identity.st_dev != Path("/").stat().st_dev):
        raise ValueError("private Pi scratch is not root-only on the system disk")


def _write_public(
    root: Path, public_root: Path, item: InventoryItem, ordinal: int,
) -> tuple[dict[str, object], dict[str, str]]:
    relative = _source_relative(root, item.record.source)
    name = f"{item.component_id}/{item.kind}/{ordinal}.bin"
    target = resolve_member(public_root, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    source_record = copy_stable_regular(item.record.source, target)
    if source_record != item.record or not _public_is_safe(target):
        raise ValueError("public candidate changed or requires private classification")
    size, digest = _digest(target)
    return (
        {"component_id": item.component_id, "kind": item.kind,
         "path": name, "size": size, "sha256": digest},
        {"member": name, "source": "/" + relative,
         "component_id": item.component_id, "kind": item.kind},
    )


def _write_private(
    root: Path, private_root: Path, item: InventoryItem,
    ordinal: int,
) -> tuple[str, dict[str, str]]:
    name = f"{item.component_id}/{item.kind}/{ordinal}.bin"
    target = resolve_member(private_root, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    if item.kind == "light_database":
        if _fingerprint(item.record.source) != item.record:
            raise ValueError("light database changed after inventory")
        snapshot_sqlite(item.record.source, target)
    else:
        copied = copy_stable_regular(item.record.source, target)
        if copied != item.record:
            raise ValueError("private source changed during capture")
    return name, {"member": name, "source": "/" + _source_relative(root, item.record.source),
                  "component_id": item.component_id, "kind": item.kind}


def _stage_public(
    root: Path, public_root: Path, inventory: tuple[InventoryItem, ...],
    component_ids: set[str], *, installed_packages: bool,
) -> tuple[list[dict[str, object]], list[dict[str, str]]]:
    public: list[dict[str, object]] = []
    restore_map: list[dict[str, str]] = []
    counts: dict[tuple[str, str], int] = {}
    for item in inventory:
        if item.classification != "public":
            continue
        key = (item.component_id, item.kind)
        ordinal = counts.get(key, 0)
        counts[key] = ordinal + 1
        artifact, mapping = _write_public(root, public_root, item, ordinal)
        public.append(artifact)
        restore_map.append(mapping)
    if installed_packages:
        unit_paths = {
            "pi_freeze": root / "etc/systemd/system/freeze-protect.service",
            "pi_light": root / "etc/systemd/system/light-controller.service",
        }
        for component_id in sorted(component_ids):
            unit = unit_paths[component_id]
            unit_before = _fingerprint(unit)
            if str(PI_PACKAGE_VENVS[component_id].parent).replace("\\", "/") not in unit.read_text(encoding="utf-8"):
                raise ValueError("installed venv does not match service unit")
            if _fingerprint(unit) != unit_before:
                raise ValueError("service unit changed during package capture")
            kind = "hub" if component_id == "pi_freeze" else "light_controller"
            name = f"{component_id}/{kind}/installed-package.tar"
            target = resolve_member(public_root, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            record = _package_artifact(root, component_id, target)
            public.append({"component_id": component_id, "kind": kind, "path": name,
                           "size": record.size, "sha256": record.sha256})
    return public, restore_map


def _review_source_map(
    artifacts: list[dict[str, object]], restore_map: list[dict[str, str]],
) -> list[dict[str, str]]:
    result = list(restore_map)
    for artifact in artifacts:
        if str(artifact["path"]).endswith("installed-package.tar"):
            component_id = str(artifact["component_id"])
            result.append({
                "member": str(artifact["path"]),
                "source": PI_PACKAGE_VENVS[component_id].as_posix(),
                "component_id": component_id, "kind": str(artifact["kind"]),
            })
    return sorted(result, key=lambda row: row["member"])


def _validate_public_review(
    review: Path, artifacts: list[dict[str, object]], source_map: list[dict[str, str]],
) -> None:
    try:
        if review.name != "review.json" or _fingerprint(review).size > 1024 * 1024:
            raise ValueError("invalid public review file")

        def unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
            result: dict[str, object] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate public review field")
                result[key] = value
            return result

        document = json.loads(review.read_bytes(), object_pairs_hook=unique_pairs)
    except (OSError, ValueError) as exc:
        raise ValueError("public review unavailable") from exc
    if (not isinstance(document, dict) or document.get("schema_version") != 1
            or set(document) != {"schema_version", "approved", "reviewed_by", "artifacts"}
            or document.get("approved") is not True
            or not isinstance(document.get("reviewed_by"), str)
            or not document["reviewed_by"].strip()
            or document.get("artifacts") != sorted(artifacts, key=lambda row: str(row["path"]))):
        raise ValueError("public review does not match exact candidates")
    expected_map = _review_source_map(artifacts, source_map)
    mapping = review.parent / "source-map.json"
    if (_fingerprint(mapping).size > 1024 * 1024
            or mapping.read_bytes() != canonical_json(expected_map)):
        raise ValueError("public review source map changed")
    public_root = review.parent / "public"
    if not public_root.is_dir() or public_root.is_symlink():
        raise ValueError("public review candidates unavailable")
    expected_files = set()
    for artifact in artifacts:
        candidate = resolve_member(public_root, str(artifact["path"]))
        record = _fingerprint(candidate)
        if (record.size, record.sha256) != (artifact["size"], artifact["sha256"]):
            raise ValueError("public review candidate changed")
        expected_files.add(candidate)
    for candidate in public_root.rglob("*"):
        if (candidate.is_symlink() or (hasattr(candidate, "is_junction") and candidate.is_junction())
                or (candidate.is_file() and candidate not in expected_files)
                or not (candidate.is_file() or candidate.is_dir())):
            raise ValueError("unexpected public review candidate")


def prepare_public_review(
    source_root: Path, destination: Path, *, _source_map: tuple[PiSource, ...] | None = None,
) -> Path:
    """Stage exact public candidates in a private local directory for human review."""
    if (_source_map is None) != (source_root == Path("/")):
        raise ValueError("live review requires the local Pi root")
    if _source_map is None:
        _require_private_pi_scratch(destination.parent)
    if not destination.parent.is_dir() or destination.exists() or destination.is_symlink():
        raise ValueError("invalid public review destination")
    try:
        _reject_link_chain(destination.parent)
    except ValueError as exc:
        raise ValueError("invalid public review destination") from exc
    inventory = inventory_pi(source_root, source_map=PI_SOURCES if _source_map is None else _source_map)
    component_ids = {item.component_id for item in inventory.files}
    if "pi_freeze" not in component_ids or component_ids - {"pi_freeze", "pi_light"}:
        raise ValueError("unsupported Pi component selection")
    destination.mkdir(mode=0o700)
    try:
        public_root = destination / "public"
        public_root.mkdir(mode=0o700)
        artifacts, source_map = _stage_public(source_root, public_root, inventory.files, component_ids,
                                              installed_packages=_source_map is None or _source_map == PI_SOURCES)
        (destination / "source-map.json").write_bytes(
            canonical_json(_review_source_map(artifacts, source_map)),
        )
        review = destination / "review.json"
        review.write_bytes(canonical_json({
            "schema_version": 1, "approved": False, "reviewed_by": "",
            "artifacts": sorted(artifacts, key=lambda row: str(row["path"])),
        }))
        return review
    except Exception:
        shutil.rmtree(destination)
        raise


def capture_pi(
    source_root: Path, scratch: Path, usb_target: Path, age_exe: Path,
    *, public_review: Path | None = None, _source_map: tuple[PiSource, ...] | None = None,
) -> Path:
    """Capture only fixed Pi sources; test roots require an injected fixture map."""
    if (_source_map is None) != (source_root == Path("/")):
        raise ValueError("live capture requires the local Pi root")
    if _source_map is None and public_review is None:
        raise ValueError("public review is required before live capture")
    if _source_map is None:
        _require_private_pi_scratch(scratch)
    if not scratch.is_dir() or not usb_target.parent.is_dir() or usb_target.exists() or usb_target.is_symlink():
        raise ValueError("invalid capture destination")
    source_map = PI_SOURCES if _source_map is None else _source_map
    inventory = inventory_pi(source_root, source_map=source_map)
    machine_id = _machine_identity(source_root)
    component_ids = {item.component_id for item in inventory.files}
    if "pi_freeze" not in component_ids or component_ids - {"pi_freeze", "pi_light"}:
        raise ValueError("unsupported Pi component selection")
    for component_id in component_ids:
        observed = {item.kind for item in inventory.files if item.component_id == component_id}
        if observed != V2_COMPONENT_KINDS[component_id]:
            raise ValueError("incomplete Pi component inventory")
    temp_path = Path(tempfile.mkdtemp(prefix="pi-recovery-", dir=scratch))
    staged_usb = usb_target.with_name(f".{usb_target.name}-{uuid.uuid4().hex}.tmp")
    try:
        public_root = temp_path / "public"
        private_root = temp_path / "private"
        public_root.mkdir(mode=0o700)
        private_root.mkdir(mode=0o700)
        public, public_restore_map = _stage_public(
            source_root, public_root, inventory.files, component_ids,
            installed_packages=source_map == PI_SOURCES,
        )
        if public_review is not None:
            _validate_public_review(public_review, public, public_restore_map)
        bindings: dict[str, tuple[str, str]] = {}
        restore_map: list[dict[str, str]] = []
        private_count: dict[tuple[str, str], int] = {}
        by_kind = {(item.component_id, item.kind): item for item in inventory.files}
        processed: set[tuple[str, str, Path]] = set()
        for item in inventory.files:
            marker = (item.component_id, item.kind, item.record.source)
            if marker in processed:
                continue
            processed.add(marker)
            if item.kind == "weather_identity":
                continue  # copied atomically with the Hub SQLite backup below
            if item.classification == "public":
                continue
            key = (item.component_id, item.kind)
            ordinal = private_count.get(key, 0)
            private_count[key] = ordinal + 1
            if item.kind == "hub_database":
                peer = by_kind.get(("pi_freeze", "weather_identity"))
                if peer is None:
                    raise ValueError("missing weather identity")
                if (_fingerprint(item.record.source) != item.record
                        or _fingerprint(peer.record.source) != peer.record):
                    raise ValueError("Hub database or sentinel changed after inventory")
                name = f"pi_freeze/hub_database/{ordinal}.bin"
                target = resolve_member(private_root, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                snapshot_weather_pair(item.record.source, peer.record.source, target)
                companion = name + ".weather-identity"
                bindings[name] = ("pi_freeze", "hub_database")
                bindings[companion] = ("pi_freeze", "weather_identity")
                restore_map.extend((
                    {"member": name, "source": "/" + _source_relative(source_root, item.record.source),
                     "component_id": "pi_freeze", "kind": "hub_database"},
                    {"member": companion, "source": "/" + _source_relative(source_root, peer.record.source),
                     "component_id": "pi_freeze", "kind": "weather_identity"},
                ))
                continue
            name, mapping = _write_private(source_root, private_root, item, ordinal)
            bindings[name] = key
            restore_map.append(mapping)
        # A selective Light handoff must retain its own reviewed paths, including
        # the service package and clock assets, even without the Hub directory.
        reviewed = _review_source_map(public, public_restore_map)
        for component_id in sorted(component_ids):
            kind = "hub" if component_id == "pi_freeze" else "light_controller"
            public_map_name = f"{component_id}/{kind}/public-restore-map.json"
            public_map_path = resolve_member(public_root, public_map_name)
            public_map_path.parent.mkdir(parents=True, exist_ok=True)
            public_map_path.write_bytes(canonical_json([
                row for row in reviewed if row["component_id"] == component_id
            ]))
            public_map_size, public_map_hash = _digest(public_map_path)
            public.append({"component_id": component_id, "kind": kind, "path": public_map_name,
                           "size": public_map_size, "sha256": public_map_hash})
        map_name = "restore-map.json"
        (private_root / map_name).write_bytes(canonical_json(sorted(restore_map, key=lambda row: row["member"])))
        bindings[map_name] = ("pi_freeze", "environment")
        components = []
        for component_id in sorted(component_ids):
            kinds = V2_COMPONENT_KINDS[component_id]
            leading = "hub" if component_id == "pi_freeze" else "light_controller"
            revision = next((entry["sha256"] for entry in public
                             if entry["component_id"] == component_id and entry["kind"] == leading
                             and str(entry["path"]).endswith("installed-package.tar")), None)
            if revision is None and _source_map is not None:
                revision = next((entry["sha256"] for entry in public
                                 if entry["component_id"] == component_id and entry["kind"] == leading), None)
            if not isinstance(revision, str):
                raise TypeError("missing installed component identity")
            components.append({
                "id": component_id, "device_id": machine_id,
                "hardware_model": inventory.model,
                "source_revision": "sha256:" + revision,
                "capture_method": "local-console-installed-files",
                "observed_at": datetime.now(UTC).isoformat(),
                "artifact_kinds": sorted(kinds),
                "required_private_kinds": sorted(kinds & PRIVATE_KINDS),
            })
        commitment_name = "capsule-commitment.json"
        bindings[commitment_name] = ("pi_freeze", "environment")
        core = {
            "schema_version": 1, "capsule_id": uuid.uuid4().hex,
            "captured_at": datetime.now(UTC).isoformat(),
            "status": "captured_local", "functions": ["freeze"],
            "incomplete_functions": ["light"] if "pi_light" in component_ids else [],
            "identity": {"model": inventory.model, "os_id": inventory.os_id,
                         "kernel": inventory.kernel, "machine_id_hash": machine_id},
            "components": components,
            "public_artifacts": sorted(public, key=lambda row: (str(row["component_id"]), str(row["path"]))),
            "private_kinds": sorted({f"{component}:{kind}" for component, kind in bindings.values()}),
        }
        (private_root / commitment_name).write_bytes(canonical_json(core))
        encrypted = temp_path / "private.age"
        encrypt_private(private_root, encrypted, age_exe, bindings=bindings)
        private_size, private_hash = _digest(encrypted)
        index = {**core, "private_archive": {
            "path": "private.age", "size": private_size, "sha256": private_hash,
        }}
        (temp_path / "index.json").write_bytes(canonical_json(index))
        shutil.rmtree(private_root)
        _copy_to_usb(temp_path, staged_usb)
        if not _same_tree(temp_path, staged_usb):
            raise ValueError("USB copy did not match local capsule")
        if usb_target.exists() or usb_target.is_symlink():
            raise ValueError("capture target already exists")
        staged_usb.rename(usb_target)
        return usb_target
    except Exception as exc:
        if staged_usb.exists():
            shutil.rmtree(staged_usb)
        if isinstance(exc, (ValueError, OSError)):
            raise ValueError("Pi capsule capture failed") from exc  # noqa: TRY004 - redacted boundary
        raise
    finally:
        shutil.rmtree(temp_path, ignore_errors=True)
