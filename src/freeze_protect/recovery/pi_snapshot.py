"""Consistent local snapshots of live Pi SQLite and companion state."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .pi_sources import FileRecord, _fingerprint, copy_stable_regular


def _sidecar_state(database: Path) -> tuple[FileRecord | None, FileRecord | None]:
    result: list[FileRecord | None] = []
    for suffix in ("-wal", "-shm"):
        candidate = database.with_name(database.name + suffix)
        result.append(_fingerprint(candidate) if candidate.exists() else None)
    return result[0], result[1]


def _journal_mode(connection: sqlite3.Connection) -> str:
    result = connection.execute("PRAGMA journal_mode").fetchone()
    return str(result[0]).casefold() if result is not None else ""


def _backup_once(source: Path, destination: Path) -> None:
    """Use a read-only source connection and reject unsafe journal modes."""
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5.0)) as live:
        live.execute("PRAGMA query_only=ON")
        if _journal_mode(live) not in {"delete", "wal", "truncate", "persist"}:
            raise ValueError("unsupported SQLite journal mode")
        before_version = live.execute("PRAGMA data_version").fetchone()[0]
        with closing(sqlite3.connect(destination, timeout=5.0)) as copy:
            live.backup(copy, pages=100)
            result = copy.execute("PRAGMA integrity_check").fetchone()
            if result is None or result[0] != "ok":
                raise ValueError("SQLite snapshot integrity check failed")
            copy.commit()
        after_version = live.execute("PRAGMA data_version").fetchone()[0]
        if before_version != after_version:
            raise ValueError("SQLite source changed during backup")


def snapshot_sqlite(source: Path, destination: Path) -> FileRecord:
    """Create one new snapshot, rejecting concurrent source or sidecar writes."""
    if destination.exists() or destination.is_symlink() or not destination.parent.is_dir():
        raise ValueError("invalid snapshot destination")
    before = _fingerprint(source)
    sidecars = _sidecar_state(source)
    try:
        descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        _backup_once(source, destination)
        if _fingerprint(source) != before or _sidecar_state(source) != sidecars:
            raise ValueError("SQLite source changed during snapshot")
        return _fingerprint(destination)
    except (sqlite3.Error, OSError) as exc:
        destination.unlink(missing_ok=True)
        raise ValueError("SQLite snapshot failed") from exc
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def snapshot_weather_pair(
    database: Path, sentinel: Path, destination: Path,
) -> tuple[FileRecord, FileRecord]:
    """Capture the SQLite database and its weather identity as one unit."""
    companion = destination.with_name(destination.name + ".weather-identity")
    before = _fingerprint(sentinel)
    try:
        database_record = snapshot_sqlite(database, destination)
        sentinel_record = copy_stable_regular(sentinel, companion)
        if _fingerprint(sentinel) != before or sentinel_record != before:
            raise ValueError("weather sentinel changed during snapshot")
        return database_record, _fingerprint(companion)
    except Exception:
        destination.unlink(missing_ok=True)
        companion.unlink(missing_ok=True)
        raise
