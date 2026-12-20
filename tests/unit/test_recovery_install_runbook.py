"""Human handoff text must not become a hidden write procedure."""

import re
from pathlib import Path

from recovery_helpers import make_install_bundle

from freeze_protect.recovery.install_plan import TargetSpec, build_install_plan
from freeze_protect.recovery.install_runbook import render_instructions
from freeze_protect.recovery.verify import verify_bundle


def _plan(root: Path, functions: tuple[str, ...], include_gen4: bool = False):
    bundle_root, _, trusted = make_install_bundle(root)
    targets = {
        "pi_freeze": TargetSpec("pi_freeze", "shared-pi", "Pi 4"),
        "pi_light": TargetSpec("pi_light", "shared-pi", "Pi 4"),
        "roon_bridge": TargetSpec("roon_bridge", "new-nas", "Synology DSM"),
        "waveshare_dial": TargetSpec("waveshare_dial", "new-dial", "ESP32-S3 Dial"),
        "gen4_28ct": TargetSpec("gen4_28ct", "new-gen4", "gen4-ESP32-28CT"),
    }
    selected = {"freeze": {"pi_freeze"}, "light": {"pi_light"},
                "roon": {"roon_bridge", "waveshare_dial"}}
    needed = {part for function in functions for part in selected[function]}
    if include_gen4:
        needed.add("gen4_28ct")
    return build_install_plan(verify_bundle(bundle_root, trusted), functions, {
        key: target for key, target in targets.items() if key in needed
    }, include_gen4=include_gen4)


def test_freeze_and_light_share_one_pi_heading_but_keep_two_checklists(tmp_path: Path) -> None:
    text = render_instructions(_plan(tmp_path / "bundle", ("freeze", "light")))
    assert text.count("## Cilj: shared-pi") == 1
    assert "### Freeze Protect" in text
    assert "### Luc" in text
    assert "24 V" in text and "DRAIN" in text and "OFF" in text
    assert "GPIO 26/20" in text


def test_roon_requires_isolated_bridge_and_dial_identity_checks(tmp_path: Path) -> None:
    text = render_instructions(_plan(tmp_path / "bundle", ("roon",)))
    assert "### Roon Bridge" in text
    assert "izoliranem" in text
    assert "### Waveshare Dial" in text
    assert "ESP32-S3" in text
    assert "NVS" in text


def test_optional_gen4_is_read_only(tmp_path: Path) -> None:
    text = render_instructions(_plan(tmp_path / "bundle", ("freeze",), include_gen4=True))
    assert "### Gen4 28CT" in text
    assert "SAMO PRIKAZ" in text
    assert "brez ukazov ventilom" in text


def test_untrusted_model_text_cannot_inject_markdown_instructions(tmp_path: Path) -> None:
    plan = _plan(tmp_path / "bundle", ("freeze",))
    plan.components[0]["source_hardware_model"] = "Pi 4\n# INJECTED INSTRUCTION"
    text = render_instructions(plan)
    assert "INJECTED INSTRUCTION" not in text


def test_instructions_contain_no_live_write_or_supply_commands(tmp_path: Path) -> None:
    text = render_instructions(_plan(tmp_path / "bundle", ("freeze", "light", "roon"), True))
    assert "offline" in text.lower()
    assert "ne pomeni" in text.lower()
    assert not re.search(r"(?im)^\s*(ssh|esptool|docker|curl|gpioset)\b", text)
    assert "samodejnega predvajanja" in text


def test_replacement_does_not_inherit_approval_or_skip_readiness(tmp_path):
    text = render_instructions(_plan(tmp_path / "bundle", ("freeze",)))
    for required in ("30-node-red-readiness.conf", "35-time-ready.conf", "40-paired-gpio.conf",
                     "gpiod 2.3.0", "Restart=no", "paired-gpio-migration-approved"):
        assert required in text
    assert "light-dial.conf" not in text
