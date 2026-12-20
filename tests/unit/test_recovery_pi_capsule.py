"""A Pi capsule is published only after a complete encrypted local capture."""

import base64
import csv
import hashlib
import json
import sqlite3
import tarfile
from pathlib import Path

import pytest

from freeze_protect.recovery import pi_capsule
from freeze_protect.recovery.manifest import V2_COMPONENT_KINDS, canonical_json
from freeze_protect.recovery.pi_sources import PiSource
from tests.unit.test_recovery_pi_sources import _fixture_root


def _sources(root: Path, *, light: bool = False) -> tuple[PiSource, ...]:
    selected = ["pi_freeze", "pi_light"] if light else ["pi_freeze"]
    rows = []
    for component in selected:
        for kind in sorted(V2_COMPONENT_KINDS[component]):
            source = Path(
                f"/opt/rpi-freez-protect/fixture/{component}/hub_database.bin.weather-identity"
                if kind == "weather_identity" else
                f"/opt/rpi-freez-protect/fixture/{component}/{kind}.bin"
            )
            target = root / source.as_posix().lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            if kind in {"hub_database", "light_database"}:
                with sqlite3.connect(target) as connection:
                    connection.execute("CREATE TABLE state (value TEXT)")
                    connection.execute("INSERT INTO state VALUES ('DRAIN')")
            else:
                target.write_bytes(b"SECRET_CANARY=abc" if kind in {
                    "environment", "node_red_state", "light_environment", "light_role_tokens",
                } else b"fixture-public")
            private = kind in {
                "environment", "hub_database", "weather_identity", "node_red_state",
                "light_environment", "light_database", "light_role_tokens", "light_tls",
            }
            rows.append(PiSource(component, kind, source, "private" if private else "public", True))
    return tuple(rows)


def _capture(tmp_path, monkeypatch, *, light=False):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root, light=light)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    usb = tmp_path / "usb"
    usb.mkdir()
    target = usb / "capture-1"

    def fake_encrypt(source_dir, output, age_exe, *, bindings=None):
        assert source_dir.exists()
        assert bindings
        output.write_bytes(b"fixture-encrypted-archive")

    monkeypatch.setattr(pi_capsule, "encrypt_private", fake_encrypt)
    result = pi_capsule.capture_pi(
        root, scratch, target, Path("fake-age"), _source_map=sources,
    )
    return result, root, scratch, target


def test_capsule_has_only_public_bytes_and_redacted_index(tmp_path, monkeypatch):
    result, _, _, _ = _capture(tmp_path, monkeypatch)
    index_bytes = (result / "index.json").read_bytes()
    index = json.loads(index_bytes)
    assert index_bytes == canonical_json(index)
    assert index["status"] == "captured_local"
    assert index["functions"] == ["freeze"]
    assert b"SECRET_CANARY" not in index_bytes
    assert b"SECRET_CANARY" not in b"".join(
        path.read_bytes() for path in result.rglob("*") if path.is_file()
    )
    assert (result / "private.age").read_bytes() == b"fixture-encrypted-archive"


@pytest.mark.parametrize("contents", [
    pytest.param(b"[Service]\nEnvironment=FREEZE_PROTECT_HUB_TOKEN=actual-secret\n", id="unit-token"),
    pytest.param(b"proxy_set_header Authorization 'Bearer actual-secret';\n", id="nginx-auth"),
    pytest.param(b"x" * (1024 * 1024 - 5) + b"SECRET_KEY=actual-secret", id="chunk-boundary"),
])
def test_public_classifier_fails_closed_for_embedded_credentials(tmp_path, contents):
    candidate = tmp_path / "public-candidate"
    candidate.write_bytes(contents)
    assert not pi_capsule._public_is_safe(candidate)


def test_public_review_requires_explicit_approval_of_exact_candidates(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    review_dir = scratch / "review"
    proposal = pi_capsule.prepare_public_review(root, review_dir, _source_map=sources)
    assert proposal == review_dir / "review.json"
    document = json.loads(proposal.read_bytes())
    assert document["approved"] is False
    assert document["artifacts"]
    mapping = json.loads((review_dir / "source-map.json").read_bytes())
    assert len(mapping) == len(document["artifacts"])
    assert all(row["member"] and row["source"].startswith("/") for row in mapping)
    assert all((review_dir / "public" / row["path"]).is_file() for row in document["artifacts"])
    with pytest.raises(ValueError, match="public review"):
        pi_capsule._validate_public_review(proposal, document["artifacts"], mapping)
    document["approved"] = True
    document["reviewed_by"] = "local-operator"
    proposal.write_bytes(canonical_json(document))
    pi_capsule._validate_public_review(proposal, document["artifacts"], mapping)
    usb = tmp_path / "usb"
    usb.mkdir()
    monkeypatch.setattr(pi_capsule, "encrypt_private",
                        lambda _source, output, _age, *, bindings: output.write_bytes(b"encrypted"))
    assert pi_capsule.capture_pi(root, scratch, usb / "capture", Path("age"),
                                 public_review=proposal, _source_map=sources).is_dir()
    document["artifacts"][0]["sha256"] = "0" * 64
    proposal.write_bytes(canonical_json(document))
    with pytest.raises(ValueError, match="public review"):
        pi_capsule._validate_public_review(proposal, document["artifacts"][:-1], mapping)


def test_public_review_rejects_changed_reviewed_bytes_before_usb(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    review = pi_capsule.prepare_public_review(root, scratch / "review", _source_map=sources)
    document = json.loads(review.read_bytes())
    document["approved"] = True
    document["reviewed_by"] = "local-operator"
    review.write_bytes(canonical_json(document))
    inspected = review.parent / "public" / document["artifacts"][0]["path"]
    inspected.write_bytes(b"different-reviewed-bytes")
    usb = tmp_path / "usb"
    usb.mkdir()
    monkeypatch.setattr(pi_capsule, "encrypt_private", lambda *_args, **_kwargs: pytest.fail("encrypted"))
    with pytest.raises(ValueError) as error:
        pi_capsule.capture_pi(root, scratch, usb / "capture", Path("age"),
                              public_review=review, _source_map=sources)
    assert error.value.__cause__ is not None
    assert "public review" in str(error.value.__cause__)
    assert not (usb / "capture").exists()


def test_public_review_rejects_changed_source_map_before_usb(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    review = pi_capsule.prepare_public_review(root, scratch / "review", _source_map=sources)
    document = json.loads(review.read_bytes())
    document["approved"] = True
    document["reviewed_by"] = "local-operator"
    review.write_bytes(canonical_json(document))
    mapping_path = review.parent / "source-map.json"
    mapping = json.loads(mapping_path.read_bytes())
    mapping[0]["source"] = "/misleading/path"
    mapping_path.write_bytes(canonical_json(mapping))
    usb = tmp_path / "usb"
    usb.mkdir()
    monkeypatch.setattr(pi_capsule, "encrypt_private", lambda *_args, **_kwargs: pytest.fail("encrypted"))
    with pytest.raises(ValueError) as error:
        pi_capsule.capture_pi(root, scratch, usb / "capture", Path("age"),
                              public_review=review, _source_map=sources)
    assert error.value.__cause__ is not None
    assert "public review" in str(error.value.__cause__)
    assert not (usb / "capture").exists()


def test_public_review_rejects_changed_source_and_secret_candidate(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    review_dir = scratch / "review"
    proposal = pi_capsule.prepare_public_review(root, review_dir, _source_map=sources)
    document = json.loads(proposal.read_bytes())
    document["approved"] = True
    document["reviewed_by"] = "local-operator"
    proposal.write_bytes(canonical_json(document))
    candidate = next(item for item in sources if item.classification == "public")
    source = root / candidate.source.as_posix().lstrip("/")
    source.write_bytes(b"new-safe-content")
    usb = tmp_path / "usb"
    usb.mkdir()
    monkeypatch.setattr(pi_capsule, "encrypt_private", lambda *_args, **_kwargs: None)
    with pytest.raises(ValueError, match="Pi capsule capture failed") as error:
        pi_capsule.capture_pi(root, scratch, usb / "capture", Path("age"),
                              public_review=proposal, _source_map=sources)
    assert error.value.__cause__ is not None
    assert "public review" in str(error.value.__cause__)
    assert not (usb / "capture").exists()
    source.write_bytes(b"WIFI_PASSWORD=very-secret")
    with pytest.raises(ValueError):
        pi_capsule.prepare_public_review(root, scratch / "second-review", _source_map=sources)
    assert not (scratch / "second-review").exists()


def test_age_version_or_encryption_failure_aborts(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    usb = tmp_path / "usb"
    usb.mkdir()

    def reject_age(*args, **kwargs):
        raise ValueError("wrong age version")

    monkeypatch.setattr(pi_capsule, "encrypt_private", reject_age)
    with pytest.raises(ValueError):
        pi_capsule.capture_pi(root, scratch, usb / "capture", Path("bad-age"), _source_map=sources)
    assert not (usb / "capture").exists()


def test_interrupted_usb_copy_leaves_no_published_capsule(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    usb = tmp_path / "usb"
    usb.mkdir()

    def fake_encrypt(source_dir, output, age_exe, *, bindings=None):
        output.write_bytes(b"encrypted")

    def interrupted(source, staged):
        staged.mkdir()
        (staged / "partial").write_bytes(b"incomplete")
        raise OSError("USB disconnected")

    monkeypatch.setattr(pi_capsule, "encrypt_private", fake_encrypt)
    monkeypatch.setattr(pi_capsule, "_copy_to_usb", interrupted)
    with pytest.raises(ValueError):
        pi_capsule.capture_pi(root, scratch, usb / "capture", Path("age"), _source_map=sources)
    assert not (usb / "capture").exists()
    assert not any(usb.iterdir())


def test_existing_target_not_overwritten(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    usb = tmp_path / "usb"
    usb.mkdir()
    target = usb / "capture"
    target.mkdir()
    (target / "old").write_bytes(b"keep")
    with pytest.raises(ValueError):
        pi_capsule.capture_pi(root, scratch, target, Path("age"), _source_map=sources)
    assert (target / "old").read_bytes() == b"keep"


def test_private_staging_permissions_and_cleanup(tmp_path, monkeypatch):
    private_roots = []

    def fake_encrypt(source_dir, output, age_exe, *, bindings=None):
        private_roots.append(source_dir)
        assert source_dir.is_dir()
        assert any(source_dir.rglob("*"))
        output.write_bytes(b"encrypted")

    monkeypatch.setattr(pi_capsule, "encrypt_private", fake_encrypt)
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    usb = tmp_path / "usb"
    usb.mkdir()
    pi_capsule.capture_pi(root, scratch, usb / "capture", Path("age"), _source_map=sources)
    assert private_roots
    assert all(not root.exists() for root in private_roots)


def test_pi_only_light_remains_incomplete(tmp_path, monkeypatch):
    result, _, _, _ = _capture(tmp_path, monkeypatch, light=True)
    index = json.loads((result / "index.json").read_bytes())
    assert {item["id"] for item in index["components"]} == {"pi_freeze", "pi_light"}
    assert index["functions"] == ["freeze"]
    assert index["incomplete_functions"] == ["light"]


def _installed_package(root: Path, *, traversal: bool = False) -> None:
    site = root / "opt/rpi-freez-protect/.venv/lib/python3.12/site-packages"
    package = site / "freeze_protect/__init__.py"
    package.parent.mkdir(parents=True)
    package.write_bytes(b"__version__ = 'fixture'\n")
    metadata = site / "rpi_freeze_protect-1.4.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: rpi-freeze-protect\nVersion: 1.4.0\n", encoding="utf-8")
    (metadata / "WHEEL").write_text("Wheel-Version: 1.0\n", encoding="utf-8")
    rows = []
    for path in (package, metadata / "METADATA", metadata / "WHEEL"):
        raw = path.read_bytes()
        digest = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
        rows.append((path.relative_to(site).as_posix(), "sha256=" + digest, str(len(raw))))
    if traversal:
        rows.append(("../outside.txt", "", ""))
    rows.append(("rpi_freeze_protect-1.4.0.dist-info/RECORD", "", ""))
    with (metadata / "RECORD").open("w", newline="", encoding="utf-8") as stream:
        csv.writer(stream).writerows(rows)


def test_installed_package_record_captures_exact_bytes(tmp_path):
    root = tmp_path / "pi"
    _installed_package(root)
    output = tmp_path / "installed-package.tar"
    record = pi_capsule._package_artifact(root, "pi_freeze", output)
    assert record.size == output.stat().st_size
    with tarfile.open(output) as archive:
        assert archive.extractfile("freeze_protect/__init__.py").read() == b"__version__ = 'fixture'\n"
        assert "rpi_freeze_protect-1.4.0.dist-info/RECORD" in archive.getnames()


def test_installed_package_record_rejects_path_escape(tmp_path):
    root = tmp_path / "pi"
    _installed_package(root, traversal=True)
    output = tmp_path / "installed-package.tar"
    with pytest.raises(ValueError):
        pi_capsule._package_artifact(root, "pi_freeze", output)
    assert not output.exists()


def test_installed_package_member_change_after_record_check_aborts(tmp_path, monkeypatch):
    root = tmp_path / "pi"
    _installed_package(root)
    output = tmp_path / "installed-package.tar"
    original_copy = pi_capsule.copy_stable_regular

    def changed_after_record(source, target):
        if source.name == "__init__.py":
            source.write_bytes(b"__version__ = 'changed-after-record'\n")
        return original_copy(source, target)

    monkeypatch.setattr(pi_capsule, "copy_stable_regular", changed_after_record)
    with pytest.raises(ValueError, match="installed package"):
        pi_capsule._package_artifact(root, "pi_freeze", output)
    assert not output.exists()


def test_live_review_destination_rejected_before_reading_candidates(tmp_path, monkeypatch):
    def unexpected_inventory(*_args, **_kwargs):
        pytest.fail("inventory must not run before local scratch validation")

    monkeypatch.setattr(pi_capsule, "inventory_pi", unexpected_inventory)
    with pytest.raises(ValueError, match="private Pi scratch"):
        pi_capsule.prepare_public_review(Path("/"), tmp_path / "unsafe-review")
    assert not (tmp_path / "unsafe-review").exists()


def test_linked_review_parent_rejected_before_copy(tmp_path):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    actual = tmp_path / "actual"
    actual.mkdir()
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(actual, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is not permitted by this Windows host")
    with pytest.raises(ValueError, match="review destination"):
        pi_capsule.prepare_public_review(root, linked / "review", _source_map=sources)
    assert not any(actual.iterdir())


def test_database_change_after_inventory_aborts(tmp_path, monkeypatch):
    root = _fixture_root(tmp_path / "pi")
    sources = _sources(root)
    database = root / "opt/rpi-freez-protect/fixture/pi_freeze/hub_database.bin"
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    usb = tmp_path / "usb"
    usb.mkdir()
    original = pi_capsule.inventory_pi

    def changed_inventory(*args, **kwargs):
        result = original(*args, **kwargs)
        with sqlite3.connect(database) as connection:
            connection.execute("UPDATE state SET value='CHANGED'")
        return result

    def fake_encrypt(source_dir, output, age_exe, *, bindings=None):
        output.write_bytes(b"encrypted")

    monkeypatch.setattr(pi_capsule, "inventory_pi", changed_inventory)
    monkeypatch.setattr(pi_capsule, "encrypt_private", fake_encrypt)
    with pytest.raises(ValueError) as error:
        pi_capsule.capture_pi(root, scratch, usb / "capture", Path("age"), _source_map=sources)
    assert error.value.__cause__ is not None
    assert "changed" in str(error.value.__cause__).lower()
    assert not (usb / "capture").exists()


def _profile_with_packages(tmp_path: Path, *, bad_example=False):
    from tests.unit.test_recovery_pi_sources import _full_profile

    root = _full_profile(tmp_path / "pi")
    example = (b"\nexport FREEZE_PROTECT_ADMIN_TOKEN='local-admin-token'\n"
               b"export FREEZE_PROTECT_DISPLAY_TOKEN='local-display-token'\n")
    for venv in pi_capsule.PI_PACKAGE_VENVS.values():
        site = root / venv.parent.parent.as_posix().lstrip("/") / "lib/python3.13/site-packages"
        files = {
            "freeze_protect/recovery/pi_capsule.py": Path(pi_capsule.__file__).read_bytes(),
            "rpi_freeze_protect-1.4.0.dist-info/METADATA": b"Name: rpi-freeze-protect\n" + (
                example.replace(b"local-admin-token", b"unreviewed-value") if bad_example else example
            ),
        }
        rows = []
        for name, raw in files.items():
            dest = site / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            digest = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
            rows.append((name, "sha256=" + digest, str(len(raw))))
        rec = site / "rpi_freeze_protect-1.4.0.dist-info/RECORD"
        with rec.open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)
    for name in ("rpi-freeze-protect/freeze-protect.db", "independent-light/independent-light.db"):
        db = root / "var/lib" / name
        db.unlink()
        with sqlite3.connect(db) as connection:
            connection.execute("CREATE TABLE state (value TEXT)")
        connection.close()
    return root


def test_full_profile_reviews_and_exports_both_installed_packages(tmp_path, monkeypatch):
    from freeze_protect.recovery.pi_import import _outer

    root = _profile_with_packages(tmp_path)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    source_map = pi_capsule.PI_SOURCES
    review = pi_capsule.prepare_public_review(root, scratch / "review", _source_map=source_map)
    document = json.loads(review.read_bytes())
    assert not document["approved"]
    package_names = {a["path"] for a in document["artifacts"] if a["path"].endswith(".tar")}
    assert package_names == {"pi_freeze/hub/installed-package.tar", "pi_light/light_controller/installed-package.tar"}
    document.update(approved=True, reviewed_by="fixture")
    review.write_bytes(canonical_json(document))

    def encrypt(source, output, age_exe, *, bindings):
        paths = {row["source"] for row in json.loads((source / "restore-map.json").read_bytes())}
        assert "/etc/freeze-protect/paired-gpio.env" in paths
        assert "/etc/nginx/sites-available/light-dial.conf" in paths
        assert any(p.endswith(".so") for p in paths)
        assert not any(p.endswith(("commissioned", "migration-approved")) for p in paths)
        output.write_bytes(b"fixture-encrypted")

    monkeypatch.setattr(pi_capsule, "encrypt_private", encrypt)
    capsule = pi_capsule.capture_pi(root, scratch, tmp_path / "usb", Path("age"),
                                    _source_map=source_map, public_review=review)
    index, _, _ = _outer(capsule)
    assert index["incomplete_functions"] == ["light"]
    checked = json.loads((review.parent / "source-map.json").read_bytes())
    for component, kind in (("pi_light", "light_controller"), ("pi_freeze", "hub")):
        restore = capsule / "public" / component / kind / "public-restore-map.json"
        assert json.loads(restore.read_bytes()) == [r for r in checked if r["component_id"] == component]
    assert not any(b"SECRET_CANARY" in p.read_bytes() for p in capsule.rglob("*") if p.is_file())


def test_changed_package_example_is_never_public(tmp_path):
    root = _profile_with_packages(tmp_path, bad_example=True)
    with pytest.raises(ValueError, match="private classification"):
        pi_capsule.prepare_public_review(root, tmp_path / "review", _source_map=pi_capsule.PI_SOURCES)
    assert not (tmp_path / "review").exists()
