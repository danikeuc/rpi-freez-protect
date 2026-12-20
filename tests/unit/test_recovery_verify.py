from pathlib import Path

import pytest
from recovery_helpers import make_bundle

from freeze_protect.recovery.verify import verify_bundle


def test_signed_bundle_verifies(tmp_path: Path) -> None:
    root, _, trusted = make_bundle(tmp_path / "bundle")
    verified = verify_bundle(root, trusted)
    assert verified.manifest.bundle_id == "fixture-bundle"


@pytest.mark.parametrize("member", ["manifest.json", "public/pi/hub.bin", "private.age"])
def test_changed_core_member_is_rejected(tmp_path: Path, member: str) -> None:
    root, _, trusted = make_bundle(tmp_path / "bundle")
    path = root / member
    path.write_bytes(path.read_bytes() + b"tamper")
    with pytest.raises(ValueError):
        verify_bundle(root, trusted)


def test_missing_trusted_key_is_rejected(tmp_path: Path) -> None:
    root, _, _ = make_bundle(tmp_path / "bundle")
    with pytest.raises(ValueError):
        verify_bundle(root, b"")


def test_extra_public_file_is_rejected(tmp_path: Path) -> None:
    root, _, trusted = make_bundle(tmp_path / "bundle")
    (root / "public" / "unlisted.bin").write_bytes(b"extra")
    with pytest.raises(ValueError):
        verify_bundle(root, trusted)


def test_extra_root_file_is_rejected(tmp_path: Path) -> None:
    root, _, trusted = make_bundle(tmp_path / "bundle")
    (root / "private-index.json").write_bytes(b"should-never-be-synced")
    with pytest.raises(ValueError, match="unexpected"):
        verify_bundle(root, trusted)


def test_untrusted_receipt_is_rejected_before_cloud_handoff(tmp_path: Path) -> None:
    root, _, trusted = make_bundle(tmp_path / "bundle")
    (root / "receipts" / "untrusted.json").write_text('{"secret":"fixture-token"}', encoding="utf-8")
    with pytest.raises(ValueError):
        verify_bundle(root, trusted)
