"""Fixed-source Pi inventory rejects unsafe or unstable input."""

import base64
import csv
import hashlib
import os
import subprocess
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
    assets = {
        "etc/systemd/system/freeze-protect.service": "paired-gpio-migration/hub-baseline.service",
        "etc/systemd/system/freeze-protect-pair-gpio.service": "systemd/freeze-protect-pair-gpio.service",
        "etc/systemd/system/light-controller.service": "lighting/install/light-controller.service",
        "etc/systemd/system/light-gpio.service": "lighting/install/light-gpio.service",
        "etc/systemd/system/freeze-protect-time-ready.service": "time-sync/time-ready.service",
        "etc/systemd/system/freeze-protect.service.d/30-node-red-readiness.conf":
            "startup-readiness/30-node-red-readiness.conf",
        "etc/systemd/system/freeze-protect.service.d/35-time-ready.conf": "time-sync/35-time-ready.conf",
        "etc/systemd/system/light-controller.service.d/35-time-ready.conf": "time-sync/35-time-ready.conf",
        "etc/systemd/system/freeze-protect-pair-gpio.service.d/40-paired-gpio.conf":
            "paired-gpio-migration/paired-gpio.conf",
        "usr/local/lib/freeze-protect-time-ready.py": "time-sync/time_ready.py",
        "etc/freeze-protect/paired-gpio.env": "paired-gpio-migration/paired-gpio.env",
        "opt/rpi-freez-protect/deployment/node-red/paired_gpio_daemon.py": "node-red/paired_gpio_daemon.py",
    }
    for destination, source in assets.items():
        path = root / destination
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((Path(__file__).parents[2] / "deployment" / source).read_bytes().replace(b"\r\n", b"\n"))
        path.chmod(0o644)
        path.parent.chmod(0o755)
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


def _full_profile(root: Path) -> Path:
    _fixture_root(root)
    for desc in pi_sources.PI_SOURCES:
        file = root / desc.source.as_posix().lstrip("/")
        file.parent.mkdir(parents=True, exist_ok=True)
        if not file.exists():
            file.write_bytes(b"fixture-public" if desc.classification == "public" else b"SECRET_CANARY")
    paired = root / "opt/freeze-protect-paired-gpio/venv-2.3.0"
    (paired / "bin").mkdir()
    python = paired / "bin/python3"
    python.write_bytes(b"fixture only")
    python.chmod(0o755)
    site = paired / "lib/python3.13/site-packages"
    dist = site / "gpiod-2.3.0.dist-info"
    (dist / "METADATA").write_bytes(b"Name: gpiod\nVersion: 2.3.0\n")
    (site / "gpiod").mkdir()
    with (dist / "RECORD").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        for name in ("gpiod/__init__.py", "gpiod/_ext.cpython-313-aarch64-linux-gnu.so"):
            raw = b"fixture-driver"
            (site / name).write_bytes(raw)
            (site / name).chmod(0o644)
            digest = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
            writer.writerow([name, "sha256=" + digest, str(len(raw))])
    return root


def test_complete_deployed_profile_inventory_and_private_boundary(tmp_path):
    root = _full_profile(tmp_path)
    for marker in ("etc/freeze-protect/paired-gpio-migration-approved", "etc/independent-light/commissioned"):
        (root / marker).write_bytes(b"not transferable")
    result = pi_sources.inventory_pi(root)
    private = {item.record.source.name for item in result.files if item.classification == "private"}
    assert {"paired-gpio.env", "light-dial.conf", "RECORD", "pyvenv.cfg", "__init__.py"} <= private
    assert any(name.endswith(".so") for name in private)
    assert all(item.record.source.name not in {"paired-gpio-migration-approved", "commissioned"}
               for item in result.files)
    public = {(item.component_id, item.record.source.name)
              for item in result.files if item.classification == "public"}
    for component in ("pi_freeze", "pi_light"):
        for name in ("35-time-ready.conf", "freeze-protect-time-ready.service", "freeze-protect-time-ready.py"):
            assert (component, name) in public
    assert {("pi_freeze", name) for name in ("30-node-red-readiness.conf", "40-paired-gpio.conf",
                                              "freeze-protect-display.conf")} <= public


@pytest.mark.parametrize("name", [
    "freeze-protect.service.d/30-node-red-readiness.conf",
    "freeze-protect.service.d/35-time-ready.conf",
    "freeze-protect-pair-gpio.service.d/40-paired-gpio.conf",
    "light-controller.service.d/35-time-ready.conf",
    "freeze-protect-time-ready.service",
    "freeze-protect-pair-gpio.service",
])
@pytest.mark.parametrize("change", ["remove", "modify"])
def test_profile_requires_exact_reviewed_bytes(tmp_path, name, change):
    root = _full_profile(tmp_path)
    path = root / "etc/systemd/system" / name
    if change == "remove":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b"\n[Service]\nRestart=always\n")
    with pytest.raises(ValueError):
        pi_sources.inventory_pi(root)


def test_unknown_override_rejected_before_public_review(tmp_path):
    root = _full_profile(tmp_path)
    (root / "etc/systemd/system/freeze-protect.service.d/95-extra.conf").write_bytes(b"[Service]")
    with pytest.raises(ValueError, match="unreviewed"):
        pi_sources.inventory_pi(root)


@pytest.mark.parametrize("name", ["METADATA", "RECORD", "native"])
def test_wrong_driver_or_modified_native_code_rejected(tmp_path, name):
    root = _full_profile(tmp_path)
    site = root / "opt/freeze-protect-paired-gpio/venv-2.3.0/lib/python3.13/site-packages"
    target = next(site.glob("gpiod/*.so")) if name == "native" else site / "gpiod-2.3.0.dist-info" / name
    target.write_bytes(b"changed")
    with pytest.raises(ValueError, match="driver"):
        pi_sources.inventory_pi(root)


@pytest.mark.parametrize("change", ["restart", "extra", "stale", "owner", "fragment", "ok"])
def test_live_manager_must_match_reviewed_configuration(monkeypatch, change):
    unit = "/etc/systemd/system/freeze-protect-pair-gpio.service"
    fields = {"FragmentPath": unit, "DropInPaths": unit + ".d/40-paired-gpio.conf",
              "User": "nodered", "NeedDaemonReload": "no", "Restart": "no"}
    fields.update({
        "restart": {"Restart": "on-failure"}, "extra": {"DropInPaths": fields["DropInPaths"] + " /run/extra.conf"},
        "stale": {"NeedDaemonReload": "yes"}, "owner": {"User": "root"},
        "fragment": {"FragmentPath": "/usr/lib/systemd/system/other.service"}, "ok": {},
    }[change])

    def show(argv, **kwargs):
        assert argv[:2] == ["/usr/bin/systemctl", "show"] and kwargs["timeout"] == 5
        return subprocess.CompletedProcess(argv, 0, stdout="\n".join(f"{k}={v}" for k, v in fields.items()))

    monkeypatch.setattr(pi_sources.subprocess, "run", show)
    if change == "ok":
        pi_sources._check_effective_unit("freeze-protect-pair-gpio.service")
    else:
        with pytest.raises(ValueError, match="effective"):
            pi_sources._check_effective_unit("freeze-protect-pair-gpio.service")


@pytest.mark.skipif(os.name != "posix", reason="POSIX service permissions")
@pytest.mark.parametrize("name", [
    "etc/systemd/system/freeze-protect.service.d",
    "etc/systemd/system/light-controller.service.d/35-time-ready.conf",
    "opt/freeze-protect-paired-gpio/venv-2.3.0/lib/python3.13/site-packages/gpiod-2.3.0.dist-info/RECORD",
])
def test_untrusted_profile_permissions_stop_capture(tmp_path, name):
    root = _full_profile(tmp_path)
    path = root / name
    path.chmod(path.stat().st_mode | 0o020)
    with pytest.raises(ValueError, match="untrusted"):
        pi_sources.inventory_pi(root)


def test_driver_record_cannot_omit_an_installed_python_module(tmp_path):
    root = _full_profile(tmp_path)
    site = root / "opt/freeze-protect-paired-gpio/venv-2.3.0/lib/python3.13/site-packages"
    (site / "gpiod/line.py").write_bytes(b"fixture")
    with pytest.raises(ValueError, match="driver"):
        pi_sources.inventory_pi(root)


@pytest.mark.parametrize("case", ["recorded", "plain", "wrong-release", "different", "ambiguous"])
def test_debian_base_needs_the_documented_dietpi_identity(tmp_path, case):
    root = _fixture_root(tmp_path)
    release = "12" if case == "wrong-release" else "13"
    (root / "etc/os-release").write_text(f'ID=debian\nVERSION_ID="{release}"\n', encoding="ascii")
    if case != "plain":
        path = root / "boot/dietpi/.version"
        path.parent.mkdir(parents=True)
        version = "G_DIETPI_VERSION_CORE=10\nG_DIETPI_VERSION_SUB=6\nG_DIETPI_VERSION_RC=2\n"
        if case == "different":
            version = version.replace("CORE=10", "CORE=9")
        if case == "ambiguous":
            version += "G_DIETPI_VERSION_CORE=9\n"
        path.write_text(version, encoding="ascii")
        path.chmod(0o644)
    if case == "recorded":
        assert pi_sources.inventory_pi(root, source_map=_sources(root)).os_id == "dietpi"
    else:
        with pytest.raises(ValueError):
            pi_sources.inventory_pi(root, source_map=_sources(root))
