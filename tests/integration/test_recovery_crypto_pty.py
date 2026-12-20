"""Real age round-trip through a pseudo-terminal; fixture passphrase only."""

import os
import sys
from pathlib import Path

import pytest

AGE_BIN = os.environ.get("RECOVERY_AGE_TEST_BIN")


@pytest.mark.skipif(sys.platform == "win32" or not AGE_BIN, reason="Linux age PTY fixture job only")
def test_age_round_trip_and_wrong_passphrase(tmp_path: Path) -> None:
    import pexpect

    source = tmp_path / "private"
    source.mkdir()
    (source / "fixture.txt").write_bytes(b"fixture-secret-only")
    archive = tmp_path / "private.age"
    code = (
        "import sys; from pathlib import Path; "
        "from freeze_protect.recovery.crypto import encrypt_private, verify_private; "
        "source, archive, age = map(Path, sys.argv[2:]); "
        "encrypt_private(source, archive, age) if sys.argv[1] == 'encrypt' "
        "else verify_private(archive, age, temporary_root=source.parent)"
    )

    def spawn(operation: str) -> pexpect.spawn:
        return pexpect.spawn(
            sys.executable, ["-c", code, operation, str(source), str(archive), AGE_BIN],
            encoding="utf-8", timeout=30,
        )

    child = spawn("encrypt")
    child.expect("Enter passphrase")
    child.sendline("fixture-passphrase-only")
    child.expect("Confirm passphrase")
    child.sendline("fixture-passphrase-only")
    child.expect(pexpect.EOF)
    child.close()
    assert child.exitstatus == 0
    assert b"fixture-secret-only" not in archive.read_bytes()

    child = spawn("verify")
    child.expect("Enter passphrase")
    child.sendline("fixture-passphrase-only")
    child.expect(pexpect.EOF)
    child.close()
    assert child.exitstatus == 0

    child = spawn("verify")
    for _ in range(5):
        outcome = child.expect(["Enter passphrase", pexpect.EOF])
        if outcome == 1:
            break
        child.sendline("incorrect-fixture-passphrase")
    else:
        child.terminate(force=True)
        pytest.fail("age did not reject repeated wrong passphrases")
    child.close()
    assert child.exitstatus != 0
