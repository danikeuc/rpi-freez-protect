"""Read-only inventory of fixed Pi recovery sources; no actuator access."""

from __future__ import annotations

import base64
import csv
import hashlib
import os
import stat
import subprocess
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


_SYSTEM = Path("/etc/systemd/system")
_PAIR_VENV = Path("/opt/freeze-protect-paired-gpio/venv-2.3.0")
_PAIR_SITE = _PAIR_VENV / "lib/python3.13/site-packages"
_PAIR_DIST = _PAIR_SITE / "gpiod-2.3.0.dist-info"
_TIME_UNIT = "freeze-protect-time-ready.service"
_TIME_SCRIPT = Path("/usr/local/lib/freeze-protect-time-ready.py")
_PAIR_ENV = Path("/etc/freeze-protect/paired-gpio.env")

# A single reviewed installation profile. Re-pin only alongside reviewed
# deployment assets. Both selectable components need their own time gate.
_DROP_INS = {
    "freeze-protect.service": ("30-node-red-readiness.conf", "35-time-ready.conf"),
    "freeze-protect-pair-gpio.service": ("40-paired-gpio.conf",),
    "light-controller.service": ("35-time-ready.conf",),
    "light-gpio.service": (),
    _TIME_UNIT: (),
}

PI_SOURCES: tuple[PiSource, ...] = (
    PiSource("pi_freeze", "hub", Path("/etc/systemd/system/freeze-protect.service"), "public", True),
    PiSource("pi_freeze", "paired_daemon", Path("/opt/rpi-freez-protect/deployment/node-red/paired_gpio_daemon.py"), "public", True),
    PiSource("pi_freeze", "paired_daemon", Path("/opt/rpi-freez-protect/deployment/node-red/paired_gpio_client.py"), "public", True),
    PiSource("pi_freeze", "paired_daemon", Path("/etc/systemd/system/freeze-protect-pair-gpio.service"), "public", True),
    PiSource("pi_freeze", "node_red", Path("/opt/rpi-freez-protect/deployment/node-red/freeze-protect-paired-relay.json"), "public", True),
    PiSource("pi_freeze", "gateway", Path("/etc/nginx/sites-available/freeze-protect-display.conf"), "public", True),
    PiSource("pi_freeze", "environment", Path("/etc/rpi-freeze-protect/environment"), "private", True),
    PiSource("pi_freeze", "environment", Path("/etc/rpi-freeze-protect/node-red.env"), "private", True),
    PiSource("pi_freeze", "hub_database", Path("/var/lib/rpi-freeze-protect/freeze-protect.db"), "private", True),
    PiSource("pi_freeze", "weather_identity", Path("/var/lib/rpi-freeze-protect/freeze-protect.db.weather-identity"), "private", True),
    PiSource("pi_freeze", "node_red_state", Path("/mnt/dietpi_userdata/node-red/flows.json"), "private", True),
    PiSource("pi_freeze", "node_red_state", Path("/mnt/dietpi_userdata/node-red/settings.js"), "private", True),
    PiSource("pi_freeze", "node_red_state", Path("/mnt/dietpi_userdata/node-red/flows_cred.json"), "private", True),
    PiSource("pi_freeze", "node_red_state", Path("/etc/systemd/system/node-red.service.d/override.conf"), "private", True),
    PiSource("pi_freeze", "environment", _PAIR_ENV, "private", True),
    PiSource("pi_freeze", "environment", _PAIR_VENV / "pyvenv.cfg", "private", True),
    PiSource("pi_freeze", "environment", _PAIR_DIST / "RECORD", "private", True),
    PiSource("pi_freeze", "environment", _PAIR_DIST / "METADATA", "private", True),
    PiSource("pi_freeze", "environment", _PAIR_DIST / "WHEEL", "private", True),
    PiSource("pi_light", "light_environment", Path("/etc/nginx/sites-available/light-dial.conf"), "private", True),
    *(PiSource(component, kind, path, "public", True)
      for component, kind in (("pi_freeze", "hub"), ("pi_light", "light_controller"))
      for path in (_SYSTEM / _TIME_UNIT, _TIME_SCRIPT)),
    *(PiSource(component, kind, _SYSTEM / f"{name}.d" / drop, "public", True)
      for name, component, kind in (
          ("freeze-protect.service", "pi_freeze", "hub"),
          ("freeze-protect-pair-gpio.service", "pi_freeze", "paired_daemon"),
          ("light-controller.service", "pi_light", "light_controller"),
      ) for drop in _DROP_INS[name]),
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
    _PAIR_VENV.as_posix(), _PAIR_ENV.as_posix(), _TIME_SCRIPT.as_posix(),
    "/opt/rpi-freez-protect", "/opt/independent-light", "/etc/rpi-freeze-protect",
    "/etc/independent-light", "/var/lib/rpi-freeze-protect", "/var/lib/independent-light",
    "/mnt/dietpi_userdata/node-red", "/etc/systemd/system", "/etc/nginx/sites-available",
))
_UNITS = {
    "freeze-protect.service": "freezeprotect",
    "freeze-protect-pair-gpio.service": "nodered",
    "light-controller.service": "independent-light",
    "light-gpio.service": "independent-light",
    _TIME_UNIT: "root",
}


_PROFILE_HASHES = {
    _SYSTEM / "freeze-protect.service":
        "9b5efc26fbee6fdfbb9d50bc1895470c046e667e2e28618134067d801c863718",
    _SYSTEM / "freeze-protect-pair-gpio.service":
        "0ce0b112ae54783846784ccb1fb77f17748c830392deb612391047d22da840ff",
    _SYSTEM / "light-controller.service":
        "0920c3e5733a771c825b3b8a40e21937d1d76442527f29d904402882af9549bd",
    _SYSTEM / "light-gpio.service":
        "ec7bcdf97629a8b48a4863e5ddbc1f177e948340ce91af7966c9aa3fd546e0c5",
    _SYSTEM / _TIME_UNIT:
        "63cb7c8dbc7c13666c65a10ea1dfcbffc9f639d1f3abd64262056c4dc185c5e8",
    _SYSTEM / "freeze-protect.service.d/30-node-red-readiness.conf":
        "4287cb21410d3ae8e1b1e02fd7f0216f513ebb788389976fa124a673553face6",
    _SYSTEM / "freeze-protect.service.d/35-time-ready.conf":
        "a1c4a9495d15b475b2545ac6b05c7037ae6d5596423824bf91b861644fdbfbd2",
    _SYSTEM / "light-controller.service.d/35-time-ready.conf":
        "a1c4a9495d15b475b2545ac6b05c7037ae6d5596423824bf91b861644fdbfbd2",
    _SYSTEM / "freeze-protect-pair-gpio.service.d/40-paired-gpio.conf":
        "8198c016d5688b0573f68908d3e4e7c0b8e36fcfa33cc6811963daac28f4bacd",
    _TIME_SCRIPT:
        "8058acf35af8e9d5a16f8c6a7369b2ddf233c0631da3211c183a09d4ccf21395",
    _PAIR_ENV:
        "1e4b0b011e3978b200a503ba43b32005c715ff9a04bc2e0785bb1a2b93eb04f4",
    Path("/opt/rpi-freez-protect/deployment/node-red/paired_gpio_daemon.py"):
        "ef96336ec9fd299459adb4bc751aac4ef5bf7f992fb0757886e496851c73b51f",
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


def _identity_value(document: str, name: str) -> str:
    values = [line.partition("=")[2].strip() for line in document.splitlines()
              if line.startswith(name + "=")]
    if len(values) != 1:
        raise ValueError("missing or ambiguous Pi identity field")
    value = values[0]
    return value[1:-1] if len(value) >= 2 and value[0] in {"'", '"'} and value[0] == value[-1] else value


def _read_identity(root: Path) -> tuple[str, str, str]:
    try:
        model = (root / "proc/device-tree/model").read_bytes().rstrip(b"\0").decode("ascii")
        os_release = (root / "etc/os-release").read_text(encoding="utf-8")
        kernel = (root / "proc/sys/kernel/osrelease").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as exc:
        raise ValueError("Pi identity unavailable") from exc
    os_id = _identity_value(os_release, "ID")
    # The 2026-10-18 diagnostic records Debian 13 plus a separate DietPi
    # version file. Preserve the existing capsule platform ID for this pair.
    if os_id == "debian" and _identity_value(os_release, "VERSION_ID") == "13":
        marker = _fingerprint(root / "boot/dietpi/.version")
        _check_owner(root, marker)
        if marker.size > 16384:
            raise ValueError("unexpected DietPi marker size")
        try:
            document = marker.source.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ValueError("DietPi identity unavailable") from exc
        version = tuple(_identity_value(document, "G_DIETPI_VERSION_" + field)
                        for field in ("CORE", "SUB", "RC"))
        if version != ("10", "6", "2") or _fingerprint(marker.source) != marker:
            raise ValueError("unreviewed or changing DietPi identity")
        os_id = "dietpi"
    if not model.startswith("Raspberry Pi 4 Model B") or os_id != "dietpi" or not kernel:
        raise ValueError("Pi identity does not match reviewed hardware")
    return model, os_id, kernel


def _check_effective_unit(name: str) -> None:
    # Only the local, running manager can report inherited, vendor or
    # transient overrides and a daemon still using stale unit definitions.
    try:
        result = subprocess.run(
            ["/usr/bin/systemctl", "show", "--all", "--no-pager",
             "--property=FragmentPath,DropInPaths,NeedDaemonReload,User,Restart", name],
            timeout=5, capture_output=True, check=True, text=True,
        )
        fields = dict(line.split("=", 1) for line in result.stdout.splitlines())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("service configuration unavailable") from exc
    unit = _SYSTEM / name
    drops = [(_SYSTEM / f"{name}.d" / drop).as_posix() for drop in _DROP_INS[name]]
    expected_restart = "no" if name in {_TIME_UNIT, "freeze-protect-pair-gpio.service"} else "on-failure"
    if (fields.get("FragmentPath") != unit.as_posix() or "DropInPaths" not in fields
            or fields["DropInPaths"].split() != drops or fields.get("NeedDaemonReload") != "no"
            or "User" not in fields or (fields["User"] or "root") != _UNITS[name]
            or fields.get("Restart") != expected_restart):
        raise ValueError("unexpected effective service configuration")


def _check_owner(root: Path, record: FileRecord) -> None:
    if os.name == "posix" and (record.uid != root.stat().st_uid or record.mode & 0o022):
        raise ValueError("untrusted service asset")


def _service_owners(root: Path) -> dict[str, str]:
    for name in _UNITS:
        directory = _rooted(root, _SYSTEM / f"{name}.d")
        _reject_link_chain(directory)
        expected = set(_DROP_INS[name])
        if directory.exists():
            if not directory.is_dir() or not expected or {p.name for p in directory.iterdir()} != expected:
                raise ValueError("unreviewed service override")
            info = directory.stat()
            if os.name == "posix" and (info.st_uid != root.stat().st_uid or info.st_mode & 0o022):
                raise ValueError("untrusted service override directory")
        elif expected:
            raise ValueError("missing service override")
        if root == Path("/"):
            _check_effective_unit(name)
    for path, digest in _PROFILE_HASHES.items():
        record = _fingerprint(_rooted(root, path))
        _check_owner(root, record)
        if record.sha256 != digest:
            raise ValueError("unexpected service profile")
    return dict(_UNITS)


def _paired_driver(root: Path, records: dict[Path, FileRecord]) -> list[InventoryItem]:
    """Capture installed gpiod code privately without executing the source venv."""
    for path, state in records.items():
        if path.is_relative_to(_PAIR_VENV):
            _check_owner(root, state)
    record_path = records[_PAIR_DIST / "RECORD"]
    if record_path.size > 2 * 1024 * 1024:
        raise ValueError("driver RECORD too large")
    metadata = records[_PAIR_DIST / "METADATA"]
    lines = metadata.source.read_text(encoding="utf-8").splitlines()
    if "Name: gpiod" not in lines or "Version: 2.3.0" not in lines:
        raise ValueError("unexpected paired driver version")
    interpreter = _fingerprint(_rooted(root, _PAIR_VENV / "bin/python3"))
    _check_owner(root, interpreter)
    if os.name == "posix" and not interpreter.mode & 0o111:
        raise ValueError("unusable paired interpreter")
    with record_path.source.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    if _fingerprint(record_path.source) != record_path or _fingerprint(metadata.source) != metadata:
        raise ValueError("driver metadata changed")
    result = []
    seen = set()
    for row in rows:
        if len(row) != 3:
            raise ValueError("invalid driver RECORD")
        name, digest, size = row
        if not name.startswith("gpiod/") or not name.endswith((".py", ".so")):
            continue
        if ("\\" in name or ":" in name or any(part in {"", ".", ".."} for part in name.split("/"))
                or name.casefold() in seen):
            raise ValueError("unsafe driver path")
        seen.add(name.casefold())
        record = _fingerprint(_rooted(root, _PAIR_SITE / name))
        _check_owner(root, record)
        encoded = base64.urlsafe_b64encode(bytes.fromhex(record.sha256)).rstrip(b"=").decode()
        if digest != "sha256=" + encoded or size != str(record.size):
            raise ValueError("paired driver differs from RECORD")
        result.append(InventoryItem("pi_freeze", "environment", "private", record))
    site = _rooted(root, _PAIR_SITE)
    observed = set()
    for path in (site / "gpiod").rglob("*"):
        _reject_link_chain(path)
        if path.suffix in {".py", ".so"}:
            observed.add(path.relative_to(site).as_posix())
    if (observed != {r.record.source.relative_to(site).as_posix() for r in result}
            or "gpiod/__init__.py" not in observed or not any(name.endswith(".so") for name in observed)):
        raise ValueError("incomplete paired driver")
    return result


def inventory_pi(root: Path, *, source_map: tuple[PiSource, ...] = PI_SOURCES) -> PiInventory:
    """Read the reviewed source list and redacted identity, without writing to the Pi."""
    model, os_id, kernel = _read_identity(root)
    if root == Path("/") and source_map != PI_SOURCES:
        raise ValueError("live inventory requires the full reviewed profile")
    owners = _service_owners(root)
    records: dict[Path, FileRecord] = {}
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
        if item.source in _PROFILE_HASHES:
            _check_owner(root, record)
            if record.sha256 != _PROFILE_HASHES[item.source]:
                raise ValueError("service profile changed after verification")
        records[item.source] = record
        items.append(InventoryItem(item.component_id, item.kind, item.classification, record))
    if source_map == PI_SOURCES:
        items.extend(_paired_driver(root, records))
    return PiInventory(model, os_id, kernel, owners, tuple(items))
