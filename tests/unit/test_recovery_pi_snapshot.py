"""Read-only live-data snapshot behavior on synthetic SQLite files."""

import sqlite3
from pathlib import Path

import pytest

from freeze_protect.recovery import pi_snapshot
from freeze_protect.recovery.pi_sources import copy_stable_regular


def _database(path: Path) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute("INSERT INTO settings VALUES ('mode', 'DRAIN')")


def test_online_backup_is_integral(tmp_path):
    source = tmp_path / "live.db"
    _database(source)
    output = tmp_path / "snapshot.db"
    result = pi_snapshot.snapshot_sqlite(source, output)
    assert result.size == output.stat().st_size
    with sqlite3.connect(output) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT value FROM settings WHERE key='mode'").fetchone()[0] == "DRAIN"
    assert source.exists()


def test_source_writes_or_unsupported_journal_stop(tmp_path, monkeypatch):
    source = tmp_path / "live.db"
    _database(source)
    output = tmp_path / "snapshot.db"
    original = pi_snapshot._backup_once

    def changed_source(source_path, target_path):
        original(source_path, target_path)
        with sqlite3.connect(source_path) as connection:
            connection.execute("UPDATE settings SET value='SUPPLY' WHERE key='mode'")

    monkeypatch.setattr(pi_snapshot, "_backup_once", changed_source)
    with pytest.raises(ValueError, match="changed"):
        pi_snapshot.snapshot_sqlite(source, output)
    assert not output.exists()
    monkeypatch.setattr(pi_snapshot, "_backup_once", original)
    monkeypatch.setattr(pi_snapshot, "_journal_mode", lambda connection: "off")
    with pytest.raises(ValueError, match="journal"):
        pi_snapshot.snapshot_sqlite(source, output)
    assert not output.exists()


def test_changed_weather_sentinel_aborts_pair(tmp_path, monkeypatch):
    source = tmp_path / "live.db"
    _database(source)
    sentinel = tmp_path / "live.db.weather-identity"
    sentinel.write_text("fixture-identity", encoding="utf-8")
    output = tmp_path / "snapshot.db"
    original = pi_snapshot.snapshot_sqlite

    def changed_sentinel(database, destination):
        result = original(database, destination)
        sentinel.write_text("new-identity", encoding="utf-8")
        return result

    monkeypatch.setattr(pi_snapshot, "snapshot_sqlite", changed_sentinel)
    with pytest.raises(ValueError, match="sentinel"):
        pi_snapshot.snapshot_weather_pair(source, sentinel, output)
    assert not output.exists()
    assert not (tmp_path / "snapshot.db.weather-identity").exists()


def test_changed_node_red_flow_aborts(tmp_path, monkeypatch):
    source = tmp_path / "flows.json"
    source.write_bytes(b'[{"safe":true}]')
    output = tmp_path / "captured.json"
    from freeze_protect.recovery import pi_sources

    original = pi_sources._fingerprint
    calls = 0

    def mutate_on_second_read(path):
        nonlocal calls
        calls += 1
        if calls == 2:
            source.write_bytes(b'[{"changed":true}]')
        return original(path)

    monkeypatch.setattr(pi_sources, "_fingerprint", mutate_on_second_read)
    with pytest.raises(ValueError, match="changed"):
        copy_stable_regular(source, output)
    assert not output.exists()


def test_no_service_or_gpio_mutation(tmp_path, monkeypatch):
    source = tmp_path / "live.db"
    _database(source)
    monkeypatch.setattr("subprocess.run", lambda *args, **kwargs: pytest.fail("external command called"))
    output = tmp_path / "snapshot.db"
    pi_snapshot.snapshot_sqlite(source, output)
    assert output.exists()
