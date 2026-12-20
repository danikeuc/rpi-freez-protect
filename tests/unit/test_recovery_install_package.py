"""The installer publishes selected public bytes only after final revalidation."""

import hashlib
import json
from pathlib import Path

import pytest
from recovery_helpers import make_install_bundle

from freeze_protect.recovery.install_package import prepare_install_package
from freeze_protect.recovery.install_plan import TargetSpec, build_install_plan
from freeze_protect.recovery.receipts import Receipt, append_receipt
from freeze_protect.recovery.verify import verify_bundle


def _setup(tmp_path: Path, *, functions: tuple[str, ...] = ("freeze", "light", "roon")):
    root, key, trusted = make_install_bundle(tmp_path / "bundle", functions=functions)
    bundle = verify_bundle(root, trusted)
    plan = build_install_plan(bundle, ("freeze",), {
        "pi_freeze": TargetSpec("pi_freeze", "replacement-pi", "Pi 4"),
    })
    return root, key, bundle, plan


def test_copies_only_selected_public_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _, bundle, plan = _setup(tmp_path)
    calls = []
    monkeypatch.setattr("freeze_protect.recovery.install_package.verify_private",
                        lambda *args, **kwargs: calls.append((args, kwargs)))
    output = prepare_install_package(bundle, plan, tmp_path / "out", Path("age"),
                                     temporary_root=tmp_path)
    assert len(calls) == 1
    assert calls[0][0][0] == root / "private.age"
    assert calls[0][1] == {"temporary_root": tmp_path}
    assert {p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()} == {
        "plan.json", "README.md",
        *(f"public/{item['path']}" for item in plan.public_artifacts),
    }
    assert json.loads((output / "plan.json").read_text()) == plan.to_document()
    assert b"encrypted-fixture-only" not in b"".join(p.read_bytes() for p in output.rglob("*") if p.is_file())


def test_private_verification_required_without_extraction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, bundle, plan = _setup(tmp_path)
    with pytest.raises(ValueError, match="age"):
        prepare_install_package(bundle, plan, tmp_path / "out", None)
    with pytest.raises(ValueError, match="scratch"):
        prepare_install_package(bundle, plan, tmp_path / "out", Path("age"))
    monkeypatch.setattr("freeze_protect.recovery.install_package.verify_private",
                        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("wrong passphrase")))
    with pytest.raises(ValueError, match="wrong passphrase"):
        prepare_install_package(bundle, plan, tmp_path / "out", Path("age"), temporary_root=tmp_path)
    assert not (tmp_path / "out").exists()
    assert not list(tmp_path.glob(".out-*.tmp"))


def test_tamper_leaves_no_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _, bundle, plan = _setup(tmp_path)
    monkeypatch.setattr("freeze_protect.recovery.install_package.verify_private", lambda *args, **kwargs: None)
    (root / "public/pi_freeze/hub.bin").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="hash"):
        prepare_install_package(bundle, plan, tmp_path / "out", Path("age"), temporary_root=tmp_path)
    assert not (tmp_path / "out").exists()


def test_receipt_change_during_copy_aborts_even_if_grade_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, key, bundle, plan = _setup(tmp_path)
    monkeypatch.setattr("freeze_protect.recovery.install_package.verify_private", lambda *args, **kwargs: None)
    from freeze_protect.recovery import install_package

    original = install_package.shutil.copyfile
    changed = False

    def copy_and_append(source: Path, target: Path):
        nonlocal changed
        result = original(source, target)
        if not changed:
            changed = True
            monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
            append_receipt(root, Receipt.new(
                bundle_id="fixture-system", manifest_sha256=bundle.manifest_sha256,
                component_id="pi_freeze", device_id="source-pi", phase="uploaded",
                result="passed", evidence_hash="a" * 64, machine_id="fixture-host",
            ), key)
        return result

    monkeypatch.setattr(install_package.shutil, "copyfile", copy_and_append)
    with pytest.raises(ValueError, match="changed"):
        prepare_install_package(bundle, plan, tmp_path / "out", Path("age"), temporary_root=tmp_path)
    assert not (tmp_path / "out").exists()


def test_output_alias_into_bundle_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _, bundle, plan = _setup(tmp_path)
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(root, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlink unavailable")
    monkeypatch.setattr("freeze_protect.recovery.install_package.verify_private", lambda *args, **kwargs: None)
    with pytest.raises(ValueError, match="output"):
        prepare_install_package(bundle, plan, alias / "out", Path("age"), temporary_root=tmp_path)


def test_existing_output_is_never_overwritten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, bundle, plan = _setup(tmp_path)
    output = tmp_path / "out"
    output.mkdir()
    (output / "keep").write_text("original")
    monkeypatch.setattr("freeze_protect.recovery.install_package.verify_private", lambda *args, **kwargs: None)
    with pytest.raises(ValueError, match="output"):
        prepare_install_package(bundle, plan, output, Path("age"), temporary_root=tmp_path)
    assert (output / "keep").read_text() == "original"


def test_source_and_output_hashes_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _, bundle, plan = _setup(tmp_path)
    monkeypatch.setattr("freeze_protect.recovery.install_package.verify_private", lambda *args, **kwargs: None)
    output = prepare_install_package(bundle, plan, tmp_path / "out", Path("age"), temporary_root=tmp_path)
    for item in plan.public_artifacts:
        source = root / "public" / item["path"]
        target = output / "public" / item["path"]
        assert hashlib.sha256(source.read_bytes()).hexdigest() == hashlib.sha256(target.read_bytes()).hexdigest() == item["sha256"]
