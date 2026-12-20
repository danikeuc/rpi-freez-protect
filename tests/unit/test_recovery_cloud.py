import shutil
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from recovery_helpers import make_bundle

from freeze_protect.recovery.cloud import (
    copy_to_onedrive,
    resolve_personal_onedrive_root,
    verify_download,
)
from freeze_protect.recovery.verify import verify_bundle


def test_copy_is_only_pending_and_never_overwrites(tmp_path: Path) -> None:
    root, _, trusted = make_bundle(tmp_path / "bundle")
    verified = verify_bundle(root, trusted)
    onedrive = tmp_path / "OneDrive"
    onedrive.mkdir()
    copied = copy_to_onedrive(verified, onedrive)
    assert copied == onedrive / "fixture-bundle"
    assert (copied / "manifest.sig").exists()
    with pytest.raises(FileExistsError):
        copy_to_onedrive(verified, onedrive)


def test_personal_onedrive_root_rejects_business_or_linked_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    personal = tmp_path / "OneDrive Personal"
    business = tmp_path / "OneDrive Business"
    personal.mkdir()
    business.mkdir()
    monkeypatch.setenv("OneDriveConsumer", str(personal))
    monkeypatch.setenv("OneDriveCommercial", str(business))
    assert resolve_personal_onedrive_root(personal) == personal.resolve()
    with pytest.raises(ValueError):
        resolve_personal_onedrive_root(business)
    with pytest.raises(ValueError):
        resolve_personal_onedrive_root(personal / "subfolder")
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(personal, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks require privileges on this Windows host")
    with pytest.raises(ValueError):
        resolve_personal_onedrive_root(linked)


def test_changed_copy_never_enters_synced_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, trusted = make_bundle(tmp_path / "bundle")
    verified = verify_bundle(root, trusted)
    onedrive = tmp_path / "OneDrive"
    onedrive.mkdir()
    original_copytree = shutil.copytree

    def changed_copy(source: Path, destination: Path, *args: object, **kwargs: object) -> Path:
        result = original_copytree(source, destination, *args, **kwargs)
        if Path(source) == root:
            assert not list(onedrive.iterdir())
            (destination / "public" / "pi" / "hub.bin").write_bytes(b"changed during copy")
        return result

    monkeypatch.setattr("freeze_protect.recovery.cloud.shutil.copytree", changed_copy)
    with pytest.raises(ValueError, match="hash"):
        copy_to_onedrive(verified, onedrive)
    assert not list(onedrive.iterdir())


def test_resealed_source_cannot_be_copied_under_old_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    verified = verify_bundle(root, trusted)
    onedrive = tmp_path / "OneDrive"
    onedrive.mkdir()
    original_copytree = shutil.copytree

    def resealed_copy(source: Path, destination: Path, *args: object, **kwargs: object) -> Path:
        result = original_copytree(source, destination, *args, **kwargs)
        if Path(source) == root:
            raw = (destination / "manifest.json").read_bytes().replace(b"fixture-bundle", b"other-bundle")
            private = serialization.load_pem_private_key(key.read_bytes(), password=b"fixture-password")
            assert isinstance(private, Ed25519PrivateKey)
            (destination / "manifest.json").write_bytes(raw)
            (destination / "manifest.sig").write_bytes(private.sign(raw))
        return result

    monkeypatch.setattr("freeze_protect.recovery.cloud.shutil.copytree", resealed_copy)
    with pytest.raises(ValueError, match="changed"):
        copy_to_onedrive(verified, onedrive)
    assert not list(onedrive.iterdir())


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_partial_or_changed_download_is_not_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    download = tmp_path / "download"
    shutil.copytree(root, download)
    target = download / "public" / "pi" / "hub.bin"
    if damage == "missing":
        target.unlink()
    else:
        target.write_bytes(b"tampered")
    monkeypatch.setattr("freeze_protect.recovery.cloud.platform.node", lambda: "other-host")
    with pytest.raises(ValueError):
        verify_download(download, trusted, "origin-host", key, tmp_path / "OneDrive")
    assert not list((download / "receipts").iterdir())


def test_same_machine_and_origin_folder_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    monkeypatch.setattr("freeze_protect.recovery.cloud.platform.node", lambda: "origin-host")
    with pytest.raises(ValueError, match="machine"):
        verify_download(root, trusted, "origin-host", key, tmp_path / "OneDrive")
    monkeypatch.setattr("freeze_protect.recovery.cloud.platform.node", lambda: "other-host")
    with pytest.raises(ValueError, match="OneDrive"):
        verify_download(root, trusted, "origin-host", key, tmp_path)
    assert not list((root / "receipts").iterdir())


def test_independent_download_gets_component_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, key, trusted = make_bundle(tmp_path / "bundle")
    download = tmp_path / "download"
    shutil.copytree(root, download)
    monkeypatch.setattr("freeze_protect.recovery.cloud.platform.node", lambda: "other-host")
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    receipts = verify_download(download, trusted, "origin-host", key, tmp_path / "OneDrive")
    assert len(receipts) == 1
    assert receipts[0].exists()
