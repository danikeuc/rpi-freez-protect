"""Fixture-only Windows installer workflow; no hardware or service connections."""

import hashlib
import json
from pathlib import Path

import pytest

from freeze_protect.recovery.install_cli import main
from tests.unit.recovery_helpers import make_install_bundle


def _bundle(tmp_path: Path) -> tuple[Path, Path, Path]:
    root, _, trusted = make_install_bundle(tmp_path / "bundle", functions=("light",), include_gen4=False)
    key = tmp_path / "trusted.pub"
    key.write_bytes(trusted)
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps({"pi_light": {"label": "new-pi", "hardware_model": "Pi 4"}}))
    return root, key, targets


def _args(root: Path, key: Path, output: Path, targets: Path) -> list[str]:
    return ["--bundle", str(root), "--trusted-key", str(key), "--output", str(output),
            "--functions", "light", "--targets", str(targets)]


def _hash_tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def test_explicit_selection_prepares_public_package(tmp_path: Path) -> None:
    root, key, targets = _bundle(tmp_path)
    before = _hash_tree(root)
    output = tmp_path / "prepared"
    assert main(_args(root, key, output, targets)) == 0
    document = json.loads((output / "plan.json").read_text())
    assert document["status"] == "offline_prepared"
    assert document["selected_functions"] == ["light"]
    assert [entry["id"] for entry in document["components"]] == ["pi_light"]
    assert not (output / "private.age").exists()
    assert _hash_tree(root) == before


def test_interactive_menu_selects_functions_and_reviews_before_prepare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, key, targets = _bundle(tmp_path)
    explicit = tmp_path / "explicit"
    assert main(_args(root, key, explicit, targets)) == 0
    prompts = iter(["light", "new-pi", "Pi 4", "DA"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(prompts))
    guided = tmp_path / "guided"
    assert main(["--bundle", str(root), "--trusted-key", str(key), "--output", str(guided)]) == 0
    assert (explicit / "plan.json").read_bytes() == (guided / "plan.json").read_bytes()
    output = capsys.readouterr().out
    assert "fixture-system" in output
    assert "prepared_not_tested" in output
    assert "Pregled" in output
    review = output.split("Pregled offline priprave:", 1)[1]
    assert "source-pi" in review
    assert "new-pi" in review
    assert "Pi 4" in review
    assert "fizicna sprejetost" in review


def test_partial_or_duplicate_target_json_is_rejected(tmp_path: Path) -> None:
    root, key, targets = _bundle(tmp_path)
    output = tmp_path / "out"
    assert main(["--bundle", str(root), "--trusted-key", str(key), "--output", str(output),
                 "--functions", "light"]) != 0
    for raw in [
        '{"pi_light":{"label":"one","label":"two","hardware_model":"Pi 4"}}',
        '{"pi_light":{"label":"one","hardware_model":"Pi 4","extra":"x"}}',
        '{"pi_light":{"label":"one"}}',
    ]:
        targets.write_text(raw)
        assert main(_args(root, key, output, targets)) != 0
        assert not output.exists()


def test_sensitive_exception_is_redacted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root, key, targets = _bundle(tmp_path)
    monkeypatch.setattr("freeze_protect.recovery.install_cli.prepare_install_package",
                        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("secret-token-fixture")))
    assert main(_args(root, key, tmp_path / "out", targets)) != 0
    assert "secret-token-fixture" not in capsys.readouterr().err


def test_private_selection_requires_secure_scratch_before_output(tmp_path: Path) -> None:
    root, _, trusted = make_install_bundle(tmp_path / "bundle", functions=("freeze",))
    key = tmp_path / "trusted.pub"
    key.write_bytes(trusted)
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps({
        "pi_freeze": {"label": "new-pi", "hardware_model": "Pi 4"},
    }))
    output = tmp_path / "out"
    args = ["--bundle", str(root), "--trusted-key", str(key), "--output", str(output),
            "--functions", "freeze", "--targets", str(targets), "--age", "fixture-age"]
    assert main(args) == 2
    assert not output.exists()
    assert main([*args, "--scratch", str(root)]) == 2
    assert not output.exists()


def test_rejects_trust_key_embedded_in_bundle(tmp_path: Path) -> None:
    root, _, trusted = make_install_bundle(
        tmp_path / "bundle", functions=("light",), include_gen4=False, embed_trusted_key=True,
    )
    embedded_key = root / "public/pi_light/light_driver.bin"
    assert embedded_key.read_bytes() == trusted
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps({"pi_light": {"label": "new-pi", "hardware_model": "Pi 4"}}))
    output = tmp_path / "out"
    assert main(_args(root, embedded_key, output, targets)) != 0
    assert not output.exists()


def test_rejects_canonical_alias_to_embedded_trust_key(tmp_path: Path) -> None:
    root, _, _ = make_install_bundle(
        tmp_path / "bundle", functions=("light",), include_gen4=False, embed_trusted_key=True,
    )
    embedded_key = root / "public/pi_light/light_driver.bin"
    alias = root / "public/pi_light/../pi_light/light_driver.bin"
    assert alias.resolve() == embedded_key.resolve()
    targets = tmp_path / "targets.json"
    targets.write_text(json.dumps({"pi_light": {"label": "new-pi", "hardware_model": "Pi 4"}}))
    assert main(_args(root, alias, tmp_path / "out", targets)) != 0
    assert not (tmp_path / "out").exists()


def test_no_device_or_network_api_is_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import socket
    import subprocess

    root, key, targets = _bundle(tmp_path)
    def forbidden(*args, **kwargs):
        raise AssertionError("external device or network API opened")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    assert main(_args(root, key, tmp_path / "out", targets)) == 0
