"""Offline installer selection has no target-device side effects."""

from pathlib import Path

import pytest
from recovery_helpers import make_install_bundle

from freeze_protect.recovery.install_plan import TargetSpec, build_install_plan
from freeze_protect.recovery.receipts import Receipt, append_receipt
from freeze_protect.recovery.verify import verify_bundle


def _target(component: str, label: str, model: str) -> TargetSpec:
    return TargetSpec(component, label, model)


def test_selects_exact_function_dependencies_and_optional_display(tmp_path: Path) -> None:
    root, _, trusted = make_install_bundle(tmp_path / "bundle")
    bundle = verify_bundle(root, trusted)
    plan = build_install_plan(bundle, ("roon", "light"), {
        "pi_light": _target("pi_light", "new-pi", "Pi 4"),
        "roon_bridge": _target("roon_bridge", "new-nas", "Synology DSM"),
        "waveshare_dial": _target("waveshare_dial", "new-dial", "ESP32-S3 Dial"),
        "gen4_28ct": _target("gen4_28ct", "new-gen4", "gen4-ESP32-28CT"),
    }, include_gen4=True)
    document = plan.to_document()
    assert document["selected_functions"] == ["light", "roon"]
    assert [item["id"] for item in document["components"]] == [
        "gen4_28ct", "pi_light", "roon_bridge", "waveshare_dial",
    ]
    assert {item["component_id"] for item in document["public_artifacts"]} == {
        "gen4_28ct", "pi_light", "roon_bridge", "waveshare_dial",
    }
    assert document["private_kinds"] == ["bridge_data", "bridge_image", "nvs"]
    assert document["manifest_sha256"] == bundle.manifest_sha256
    assert len(document["receipt_set_sha256"]) == 64


def test_rejects_uncaptured_function_or_missing_target(tmp_path: Path) -> None:
    root, _, trusted = make_install_bundle(tmp_path / "bundle", functions=("freeze",), include_gen4=False)
    bundle = verify_bundle(root, trusted)
    with pytest.raises(ValueError, match="function"):
        build_install_plan(bundle, ("roon",), {})
    with pytest.raises(ValueError, match="target"):
        build_install_plan(bundle, ("freeze",), {})
    with pytest.raises(ValueError, match="component"):
        build_install_plan(bundle, ("freeze",), {
            "pi_freeze": _target("pi_freeze", "new-pi", "Pi 4"),
        }, include_gen4=True)


def test_rejects_wrong_model_and_target_label_collision(tmp_path: Path) -> None:
    root, _, trusted = make_install_bundle(tmp_path / "bundle")
    bundle = verify_bundle(root, trusted)
    with pytest.raises(ValueError, match="model"):
        build_install_plan(bundle, ("freeze",), {
            "pi_freeze": _target("pi_freeze", "new-pi", "Pi 5"),
        })
    with pytest.raises(ValueError, match="label"):
        build_install_plan(bundle, ("freeze", "roon"), {
            "pi_freeze": _target("pi_freeze", "shared", "Pi 4"),
            "roon_bridge": _target("roon_bridge", "shared", "Synology DSM"),
            "waveshare_dial": _target("waveshare_dial", "new-dial", "ESP32-S3 Dial"),
        })
    shared_pi = build_install_plan(bundle, ("freeze", "light"), {
        "pi_freeze": _target("pi_freeze", "shared-pi", "Pi 4"),
        "pi_light": _target("pi_light", "shared-pi", "Pi 4"),
    })
    assert {item["target_label"] for item in shared_pi.to_document()["components"]} == {"shared-pi"}


def test_rejects_control_characters_in_target_label(tmp_path: Path) -> None:
    root, _, trusted = make_install_bundle(tmp_path / "bundle", functions=("freeze",), include_gen4=False)
    with pytest.raises(ValueError, match="label"):
        build_install_plan(verify_bundle(root, trusted), ("freeze",), {
            "pi_freeze": _target("pi_freeze", "new\npi", "Pi 4"),
        })


def test_plan_preserves_source_identity_but_marks_target_unverified(tmp_path: Path) -> None:
    root, _, trusted = make_install_bundle(tmp_path / "bundle", functions=("freeze",), include_gen4=False)
    plan = build_install_plan(verify_bundle(root, trusted), ("freeze",), {
        "pi_freeze": _target("pi_freeze", "replacement-pi", "Pi 4"),
    })
    component = plan.to_document()["components"][0]
    assert component["source_device_id"] == "source-pi"
    assert component["target_label"] == "replacement-pi"
    assert component["target_identity"] == "unverified"
    assert component["grade"] == "prepared_not_tested"


def test_failed_receipt_never_becomes_recoverable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, key, trusted = make_install_bundle(tmp_path / "bundle", functions=("freeze",), include_gen4=False)
    bundle = verify_bundle(root, trusted)
    monkeypatch.setattr("freeze_protect.recovery.crypto.getpass.getpass", lambda _: "fixture-password")
    append_receipt(root, Receipt.new(
        bundle_id="fixture-system", manifest_sha256=bundle.manifest_sha256,
        component_id="pi_freeze", device_id="source-pi", phase="restore_tested",
        result="failed", evidence_hash="a" * 64, machine_id="fixture-host",
    ), key)
    changed = build_install_plan(verify_bundle(root, trusted), ("freeze",), {
        "pi_freeze": _target("pi_freeze", "replacement-pi", "Pi 4"),
    }).to_document()
    assert changed["components"][0]["grade"] == "failed_evidence"
