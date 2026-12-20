import shutil
import sys
from pathlib import Path

import pytest

from freeze_protect.recovery.crypto import encrypt_private, verify_private


@pytest.mark.skipif(
    shutil.which("age") is None or not sys.stdin.isatty(),
    reason="pinned age CLI and an interactive terminal are required",
)
def test_real_age_round_trip_with_fixture_private_file(tmp_path: Path) -> None:
    source = tmp_path / "private"
    source.mkdir()
    (source / "fixture.txt").write_bytes(b"fixture-only")
    archive = tmp_path / "private.age"
    encrypt_private(source, archive, Path(shutil.which("age")))
    assert b"fixture-only" not in archive.read_bytes()
    verify_private(archive, Path(shutil.which("age")), temporary_root=tmp_path)
