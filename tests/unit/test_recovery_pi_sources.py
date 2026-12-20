"""Fixed-source Pi inventory rejects unsafe or unstable input."""

import os
from pathlib import Path

import pytest

from freeze_protect.recovery import pi_sources


def _fixture_root(root: Path) -> Path:
    model = root / "proc/device-tree/model"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"Raspberry Pi 4 Model B Rev 1.1\x00")
    os_release = root / "etc/os-release"
    os_release.parent.mkdir(parents=True)
    os_release.write_text('ID=dietpi\nVERSION_ID="9.0"\n', encoding="utf-8")
    (root / "etc/machine-id").write_text("fixture-machine-identity-1234567890\n", encoding="ascii")
    kernel = root / "proc/sys/kernel/osrelease"
    kernel.parent.mkdir(parents=True)
    kernel.write_text("6.6.1-v8+\n", encoding="utf-8")
    for name, owner in (("freeze-protect.service", "freezeprotect"),
                        ("freeze-protect-pair-gpio.service", "nodered"),
                        ("light-controller.service", "independent-light"),
                        ("light-gpio.service", "independent-light")):
        unit = root / "etc/systemd/system" / name
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text(f"[Service]\nUser={owner}\n", encoding="utf-8")
    return root


def _sources(root: Path):
    public = root / "opt/rpi-freez-protect/hub.whl"
    private = root / "etc/rpi-freeze-protect/environment"
    for path, contents in ((public, b"fixture-wheel"), (private, b"SECRET_CANARY=abc")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    return (
        pi_sources.PiSource("pi_freeze", "hub", Path("/opt/rpi-freez-protect/hub.whl"), "public", True),
        pi_sources.PiSource("pi_freeze", "environment", Path("/etc/rpi-freeze-protect/environment"), "private", True),
    )


def test_inventory_only_reads_reviewed_sources(tmp_path):
    root = _fixture_root(tmp_path)
    selected = _sources(root)
    ignored = root / "home/danik/secret.txt"
    ignored.parent.mkdir(parents=True)
    ignored.write_bytes(b"NEVER_READ")
    result = pi_sources.inventory_pi(root, source_map=selected)
    assert result.model == "Raspberry Pi 4 Model B Rev 1.1"
    assert result.os_id == "dietpi"
    assert result.kernel == "6.6.1-v8+"
    assert {item.kind for item in result.files} == {"hub", "environment"}
    assert result.service_owners["freeze-protect.service"] == "freezeprotect"
    assert result.service_owners["light-controller.service"] == "independent-light"


def test_fixed_map_includes_executables_referenced_by_captured_configs():
    selected = {item.source.as_posix() for item in pi_sources.PI_SOURCES}
    assert "/opt/rpi-freez-protect/deployment/node-red/paired_gpio_client.py" in selected
    assert "/opt/independent-light/wait_executor.py" in selected


def test_missing_or_unexpected_file_fails(tmp_path):
    root = _fixture_root(tmp_path)
    selected = _sources(root)
    (root / "opt/rpi-freez-protect/hub.whl").unlink()
    with pytest.raises(ValueError):
        pi_sources.inventory_pi(root, source_map=selected)
    with pytest.raises(ValueError):
        pi_sources.inventory_pi(root, source_map=(
            pi_sources.PiSource("pi_freeze", "hub", Path("/home/fixture-user/private"), "public", True),
        ))


def test_link_or_source_swap_fails(tmp_path):
    root = _fixture_root(tmp_path)
    _sources(root)
    source = root / "opt/rpi-freez-protect/hub.whl"
    target = root / "home/other.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"elsewhere")
    source.unlink()
    try:
        os.symlink(target, source)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    with pytest.raises(ValueError):
        pi_sources.copy_stable_regular(source, root / "out.bin")


def test_source_change_during_copy_removes_partial_target(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path)
    _sources(root)
    source = root / "opt/rpi-freez-protect/hub.whl"
    target = root / "out.bin"
    original = pi_sources._fingerprint
    reads = 0

    def changing_fingerprint(path):
        nonlocal reads
        reads += 1
        if reads == 2:
            source.write_bytes(b"replacement")
        return original(path)

    monkeypatch.setattr(pi_sources, "_fingerprint", changing_fingerprint)
    with pytest.raises(ValueError, match="changed"):
        pi_sources.copy_stable_regular(source, target)
    assert not target.exists()


def test_private_path_and_value_absent_from_redacted_inventory(tmp_path):
    root = _fixture_root(tmp_path)
    result = pi_sources.inventory_pi(root, source_map=_sources(root))
    rendered = repr(result.to_redacted_document())
    assert "SECRET_CANARY" not in rendered
    assert "environment" in rendered
    assert "/etc/rpi-freeze-protect" not in rendered


def test_unknown_model_or_service_owner_fails(tmp_path):
    root = _fixture_root(tmp_path)
    selected = _sources(root)
    (root / "proc/device-tree/model").write_bytes(b"Unknown board\x00")
    with pytest.raises(ValueError):
        pi_sources.inventory_pi(root, source_map=selected)
    (root / "proc/device-tree/model").write_bytes(b"Raspberry Pi 4 Model B Rev 1.1\x00")
    (root / "etc/systemd/system/light-controller.service").write_text("[Service]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pi_sources.inventory_pi(root, source_map=selected)
