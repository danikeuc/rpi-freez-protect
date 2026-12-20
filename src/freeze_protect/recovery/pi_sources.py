"""Read-only inventory of fixed Pi recovery sources; no actuator access."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


@dataclass(frozen=True)
class PiSource:
    component_id: str
    kind: str
    source: Path
    classification: str
    required: bool


@dataclass(frozen=True)
class FileRecord:
    source: Path
    size: int
    sha256: str
    uid: int
    gid: int
    mode: int
    device: int
    inode: int
    mtime_ns: int


@dataclass(frozen=True)
class InventoryItem:
    component_id: str
    kind: str
    classification: str
    record: FileRecord


@dataclass(frozen=True)
class PiInventory:
    model: str
    os_id: str
    kernel: str
    service_owners: dict[str, str]
    files: tuple[InventoryItem, ...]

    def to_redacted_document(self) -> dict[str, object]:
        return {
            "model": self.model,
            "os_id": self.os_id,
            "kernel": self.kernel,
            "service_owners": dict(self.service_owners),
            "files": [
                {
                    "component_id": item.component_id,
                    "kind": item.kind,
                    "classification": item.classification,
                    "size": item.record.size,
                    "sha256": item.record.sha256,
                    "uid": item.record.uid,
                    "gid": item.record.gid,
                    "mode": item.record.mode,
                }
                for item in self.files
            ],
        }


PI_SOURCES: tuple[PiSource, ...] = (
    PiSource("pi_freeze", "hub", Path("/etc/systemd/system/freeze-protect.service"), "public", True),
    PiSource("pi_freeze", "paired_daemon", Path("/opt/rpi-freez-protect/deployment/node-red/paired_gpio_daemon.py"), "public", True),
    PiSource("pi_freeze", "paired_daemon", Path("/opt/rpi-freez-protect/deployment/node-red/paired_gpio_client.py"), "public", True),
    PiSource("pi_freeze", "paired_daemon", Path("/etc/systemd/system/freeze-protect-pair-gpio.service"), "public", True),
    PiSource("pi_freeze", "node_red", Path("/opt/rpi-freez-protect/deployment/node-red/freeze-protect-paired-relay.json"), "public", True),
    PiSource("pi_freeze", "gateway", Path("/etc/nginx/sites-available/freeze-protect-display"), "public", True),
    PiSource("pi_freeze", "environment", Path("/etc/rpi-freeze-protect/environment"), "private", True),
    PiSource("pi_freeze", "environment", Path("/etc/rpi-freeze-protect/node-red.env"), "private", True),
    PiSource("pi_freeze", "hub_database", Path("/var/lib/rpi-freeze-protect/freeze-protect.db"), "private", True),
    PiSource("pi_freeze", "weather_identity", Path("/var/lib/rpi-freeze-protect/freeze-protect.db.weather-identity"), "private", True),
    PiSource("pi_freeze", "node_red_state", Path("/mnt/dietpi_userdata/node-red/flows.json"), "private", True),
    PiSource("pi_freeze", "node_red_state", Path("/mnt/dietpi_userdata/node-red/settings.js"), "private", True),
    PiSource("pi_freeze", "node_red_state", Path("/mnt/dietpi_userdata/node-red/flows_cred.json"), "private", True),
    PiSource("pi_freeze", "node_red_state", Path("/etc/systemd/system/node-red.service.d/override.conf"), "private", True),
    PiSource("pi_light", "light_controller", Path("/etc/systemd/system/light-controller.service"), "public", True),
    PiSource("pi_light", "light_driver", Path("/etc/systemd/system/light-gpio.service"), "public", True),
    PiSource("pi_light", "light_driver", Path("/opt/independent-light/wait_executor.py"), "public", True),
    PiSource("pi_light", "camera_integration", Path("/etc/nginx/sites-available/light-camera.conf"), "public", True),
    PiSource("pi_light", "light_environment", Path("/etc/independent-light/controller.env"), "private", True),
    PiSource("pi_light", "light_environment", Path("/etc/independent-light/executor.env"), "private", True),
    PiSource("pi_light", "light_database", Path("/var/lib/independent-light/independent-light.db"), "private", True),
    PiSource("pi_light", "light_role_tokens", Path("/etc/independent-light/controller.env"), "private", True),
    PiSource("pi_light", "light_tls", Path("/etc/independent-light/tls/server.crt"), "private", True),
    PiSource("pi_light", "light_tls", Path("/etc/independent-light/tls/server.key"), "private", True),
)

# Installed application bytes are enumerated from these service venvs' package
# RECORD metadata by the capsule builder. No guessed wheel filename is trusted.
PI_PACKAGE_VENVS = {
    "pi_freeze": Path("/opt/rpi-freez-protect/.venv/bin/python"),
    "pi_light": Path("/opt/independent-light/venv/bin/python"),
}

_ALLOWED_ROOTS = tuple(Path(value) for value in (
    "/opt/rpi-freez-protect", "/opt/independent-light", "/etc/rpi-freeze-protect",
    "/etc/independent-light", "/var/lib/rpi-freeze-protect", "/var/lib/independent-light",
    "/mnt/dietpi_userdata/node-red", "/etc/systemd/system", "/etc/nginx/sites-available",
))
_UNITS = {
    "freeze-protect.service": "freezeprotect",
    "freeze-protect-pair-gpio.service": "nodered",
    "light-controller.service": "independent-light",
    "light-gpio.service": "independent-light",
}


def _reject_link_chain(path: Path) -> None:
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise ValueError("linked source path")


def _fingerprint(path: Path) -> FileRecord:
    _reject_link_chain(path)
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("source is not a regular file")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as source:
            opened = os.fstat(source.fileno())
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise ValueError("source changed before open")
            digest = hashlib.sha256()
            size = 0
            while chunk := source.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
            after_fd = os.fstat(source.fileno())
        after = path.lstat()
    except (OSError, FileNotFoundError) as exc:
        raise ValueError("unavailable source file") from exc
    def identity(item: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
        return (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns,
                item.st_mode, item.st_uid, item.st_gid)
    if identity(before) != identity(opened) or identity(opened) != identity(after_fd) or identity(after_fd) != identity(after):
        raise ValueError("source changed during read")
    if size != before.st_size:
        raise ValueError("source length changed")
    return FileRecord(path, size, digest.hexdigest(), before.st_uid, before.st_gid,
                      stat.S_IMODE(before.st_mode), before.st_dev, before.st_ino, before.st_mtime_ns)


def copy_stable_regular(source: Path, target: Path) -> FileRecord:
    """Copy one regular file to a new target and reject source replacement."""
    if target.exists() or target.is_symlink():
        raise ValueError("capture target exists")
    before = _fingerprint(source)
    _reject_link_chain(source)
    try:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        descriptor = os.open(source, flags)
        with os.fdopen(descriptor, "rb") as reader, target.open("xb") as writer:
            opened = os.fstat(reader.fileno())
            if (opened.st_dev, opened.st_ino) != (before.device, before.inode):
                raise ValueError("source changed before copy")
            copied = hashlib.sha256()
            size = 0
            while chunk := reader.read(1024 * 1024):
                writer.write(chunk)
                copied.update(chunk)
                size += len(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        after = _fingerprint(source)
        if (after != before or size != before.size or copied.hexdigest() != before.sha256):
            raise ValueError("source changed during copy")
        return before
    except Exception:
        target.unlink(missing_ok=True)
        raise


def _rooted(root: Path, source: Path) -> Path:
    posix = PurePosixPath(source.as_posix())
    if not source.as_posix().startswith("/") or ".." in posix.parts or not any(
        posix == PurePosixPath(prefix.as_posix())
        or posix.is_relative_to(PurePosixPath(prefix.as_posix())) for prefix in _ALLOWED_ROOTS
    ):
        raise ValueError("unreviewed source path")
    return root.joinpath(*posix.parts[1:])


def _read_identity(root: Path) -> tuple[str, str, str]:
    try:
        model = (root / "proc/device-tree/model").read_bytes().rstrip(b"\0").decode("ascii")
        os_release = (root / "etc/os-release").read_text(encoding="utf-8")
        kernel = (root / "proc/sys/kernel/osrelease").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as exc:
        raise ValueError("Pi identity unavailable") from exc
    os_id = next((line.partition("=")[2].strip().strip('"') for line in os_release.splitlines()
                  if line.startswith("ID=")), "")
    if not model.startswith("Raspberry Pi 4 Model B") or os_id != "dietpi" or not kernel:
        raise ValueError("Pi identity does not match reviewed hardware")
    return model, os_id, kernel


def _service_owners(root: Path) -> dict[str, str]:
    owners = {}
    for name, expected in _UNITS.items():
        unit = root / "etc/systemd/system" / name
        _fingerprint(unit)
        values = [line.partition("=")[2].strip() for line in unit.read_text(encoding="utf-8").splitlines()
                  if line.startswith("User=")]
        if len(values) != 1 or values[0] != expected:
            raise ValueError("unexpected service owner")
        if (root / "etc/systemd/system" / f"{name}.d").exists():
            raise ValueError("unreviewed service override")
        owners[name] = values[0]
    return owners


def inventory_pi(root: Path, *, source_map: tuple[PiSource, ...] = PI_SOURCES) -> PiInventory:
    """Read the reviewed source list and redacted identity, without writing to the Pi."""
    model, os_id, kernel = _read_identity(root)
    owners = _service_owners(root)
    items = []
    seen: set[tuple[str, str, str]] = set()
    for item in source_map:
        if item.classification not in {"public", "private"} or not item.component_id or not item.kind:
            raise ValueError("invalid source descriptor")
        source = _rooted(root, item.source)
        identity = (item.source.as_posix().casefold(), item.component_id, item.kind)
        if identity in seen:
            raise ValueError("duplicate source descriptor")
        seen.add(identity)
        try:
            record = _fingerprint(source)
        except ValueError:
            if item.required:
                raise
            continue
        items.append(InventoryItem(item.component_id, item.kind, item.classification, record))
    return PiInventory(model, os_id, kernel, owners, tuple(items))
