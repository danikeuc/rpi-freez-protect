"""Local-console and Windows handoff boundaries for the Pi recovery commands."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from freeze_protect.recovery.pi_cli import main


def test_export_refuses_missing_disconnected_load_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("freeze_protect.recovery.pi_cli._require_pi_console", lambda: None)
    monkeypatch.setattr("builtins.input", lambda _: "NO")
    monkeypatch.setattr("freeze_protect.recovery.pi_cli.capture_pi", lambda *a: pytest.fail("capture called"))
    assert main(["export", "--scratch", str(tmp_path), "--usb-target", str(tmp_path / "usb"),
                 "--age", "fixture-age", "--public-review", str(tmp_path / "review.json")]) == 2
    assert not (tmp_path / "usb").exists()


def test_review_command_requires_local_console_and_does_not_touch_usb(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    review = tmp_path / "review" / "review.json"
    monkeypatch.setattr("freeze_protect.recovery.pi_cli._require_pi_console", lambda: None)
    monkeypatch.setattr("builtins.input", lambda _: "DISCONNECTED")
    monkeypatch.setattr("freeze_protect.recovery.pi_cli.prepare_public_review",
                        lambda root, output: review)
    assert main(["review-public", "--destination", str(tmp_path / "review")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "review_required"


def test_export_passes_review_file_to_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("freeze_protect.recovery.pi_cli._require_pi_console", lambda: None)
    monkeypatch.setattr("builtins.input", lambda _: "DISCONNECTED")
    monkeypatch.setattr("freeze_protect.recovery.pi_cli._require_external_usb", lambda *a: None)
    seen = []

    def capture(*args, **kwargs):
        seen.append(kwargs["public_review"])
        return tmp_path / "usb"

    monkeypatch.setattr("freeze_protect.recovery.pi_cli.capture_pi", capture)
    review = tmp_path / "review.json"
    assert main(["export", "--scratch", str(tmp_path), "--usb-target", str(tmp_path / "usb"),
                 "--age", "fixture-age", "--public-review", str(review)]) == 0
    assert seen == [review]


@pytest.mark.skipif(sys.platform == "win32", reason="Non-Windows import boundary")
def test_import_requires_windows_before_reading_capsule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("unexpected prompt"))
    capsule = tmp_path / "capsule"
    assert main(["import", "--capsule", str(capsule), "--scratch", str(tmp_path),
                 "--destination", str(tmp_path / "staged"), "--age", "fixture-age"]) == 2
    assert not (tmp_path / "staged").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Pi import runs on Windows")
def test_import_reports_incomplete_light(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("builtins.input", lambda _: "ENCRYPTED")
    verified = SimpleNamespace(index={"functions": ["freeze"], "incomplete_functions": ["light"]})
    monkeypatch.setattr("freeze_protect.recovery.pi_cli.verify_pi_capsule", lambda *a: verified)
    monkeypatch.setattr("freeze_protect.recovery.pi_cli.stage_pi_bundle", lambda *a: scratch / "staged")
    assert main(["import", "--capsule", str(tmp_path / "capsule"), "--scratch", str(scratch),
                 "--destination", str(scratch / "staged"), "--age", "fixture-age"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "staged_not_sealed"
    assert output["available_functions"] == ["freeze"]
    assert output["incomplete_functions"] == ["light"]


@pytest.mark.skipif(sys.platform != "win32", reason="Pi import runs on Windows")
def test_cli_redacts_private_paths_and_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("builtins.input", lambda _: "ENCRYPTED")

    def failed(*_args: object) -> None:
        raise ValueError("secret-token at /private/credential")

    monkeypatch.setattr("freeze_protect.recovery.pi_cli.verify_pi_capsule", failed)
    assert main(["import", "--capsule", str(tmp_path / "capsule"), "--scratch", str(scratch),
                 "--destination", str(scratch / "staged"), "--age", "fixture-age"]) == 2
    output = capsys.readouterr()
    assert "secret-token" not in output.out + output.err
    assert "/private/credential" not in output.out + output.err


def test_no_remote_or_actuator_api_called(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("freeze_protect.recovery.pi_cli._require_pi_console", lambda: None)
    monkeypatch.setattr("builtins.input", lambda _: "DISCONNECTED")
    monkeypatch.setattr("freeze_protect.recovery.pi_cli._require_external_usb", lambda *a: None)
    monkeypatch.setattr("freeze_protect.recovery.pi_cli.capture_pi", lambda *a, **kw: tmp_path / "usb")
    assert main(["export", "--scratch", str(tmp_path), "--usb-target", str(tmp_path / "usb"),
                 "--age", "fixture-age", "--public-review", str(tmp_path / "review.json")]) == 0
    # The CLI imports only the local capture/import modules, never an SSH or actuator client.
    source = (Path(__file__).parents[2] / "src/freeze_protect/recovery/pi_cli.py").read_text()
    assert "paramiko" not in source and "requests" not in source
    assert "gpio" not in source.lower() and "supply" not in source.lower()


def test_help_shows_local_console_and_windows_boundaries(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    output = capsys.readouterr().out
    assert "local Pi console" in output
    assert "Windows" in output


def test_guide_links_to_handoff() -> None:
    repo = Path(__file__).parents[2]
    guide = repo / "deployment/pi-recovery-capture/README.md"
    assert guide.exists()
    content = guide.read_text(encoding="utf-8")
    assert "../recovery-bundle/README.md" in content
    assert (guide.parent / "../recovery-bundle/README.md").resolve().exists()
