"""Fixed offline handoff checkpoints for prepared recovery components."""

from __future__ import annotations

import re

from .install_plan import InstallPlan

_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
_CHECKLISTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "pi_freeze": (
        "Freeze Protect",
        (
            "24 V napajanje ventilov naj ostane odklopljeno; zahtevano stanje je DRAIN.",
            "Na zaupanja vredni lokalni konzoli preveri identiteto novega Pi-ja, model in izvorne artefakte.",
            "GPIO 26/20 sta sklopljen par; ukazi, odcitki in fizicni polozaj ventilov so loceni dokazi.",
            ("Preveri enote Hub, parni GPIO in uro ter 30-node-red-readiness.conf, 35-time-ready.conf in "
            "40-paired-gpio.conf. Preveri efektivni Restart=no za parni gonilnik."),
            ("Loceno preveri Python 3.13, gpiod 2.3.0, paired-gpio.env in kontrolne vsote gonilnika. "
            "Zajem ne nadomesti namestitve prevedenega modula za pravi sistem."),
            "Ne prenesi paired-gpio-migration-approved. Nadomestna naprava zahteva novo odobritev.",
            "Obnovo, storitve in preizkus izvedi samo po loceno odobrenem komisijskem postopku; ob napaki ustavi korak.",
        ),
    ),
    "pi_light": (
        "Luc",
        (
            "Breme luci naj ostane odklopljeno; zahtevano stanje je OFF.",
            "Na lokalni konzoli preveri model Pi-ja, kontroler, gonilnik in integracijo kamere.",
            ("Preveri uro in 35-time-ready.conf ter loceni poti light-camera.conf in zasebni light-dial.conf. "
            "Ne prenesi oznake commissioned. Pred vklopom je potrebna nova odobritev."),
            "Elektricno in fizicno delovanje luci zahtevata locen omejen preizkus ter dokazilo.",
        ),
    ),
    "camera_adapter_vm": (
        "Camera adapter VM",
        (
            "Preveri loceno identiteto VM in natancne artefakte adapterja.",
            "Zasebne nastavitve adapterja ostanejo v sifriranem arhivu.",
            "Prenos dogodkov in odziv luci zahtevata locen preizkus brez bremena.",
        ),
    ),
    "roon_bridge": (
        "Roon Bridge",
        (
            "Zasebno sliko Bridgea in podatke /data obnovi le po locenem postopku.",
            "Najprej preveri podatkovni posnetek v izoliranem testnem okolju, nato nacrtuj preklop.",
            "Ta paket ne zazene Dockerja ali predvajanja.",
        ),
    ),
    "waveshare_dial": (
        "Waveshare Dial",
        (
            "Pred posegom preveri ESP32-S3 identiteto, razdelitev flasha in aplikacijski hash.",
            "NVS oziroma ponovno vnasanje poverilnic ostaja zasebno; ohrani obstojece nastavitve.",
            "Zapis aplikacije in neodvisen readback zahtevata loceno odobritev.",
        ),
    ),
    "gen4_28ct": (
        "Gen4 28CT",
        (
            "Preveri tocen model gen4-ESP32-28CT in aplikacijski hash.",
            "Zaslon ostane SAMO PRIKAZ, brez ukazov ventilom.",
            "Morebiten zapis in preverjanje prikaza sta locen korak.",
        ),
    ),
}


def render_instructions(plan: InstallPlan) -> str:
    """Render reviewed text without interpolating manifest free-form fields."""
    groups: dict[str, list[str]] = {}
    for component in plan.components:
        component_id = component["id"]
        label = component["target_label"]
        if not isinstance(component_id, str) or component_id not in _CHECKLISTS:
            raise ValueError("unknown prepared component")
        if not isinstance(label, str) or not _LABEL.fullmatch(label):
            raise ValueError("invalid prepared target label")
        groups.setdefault(label, []).append(component_id)
    lines = [
        "# Offline priprava obnove",
        "",
        "Status: offline_prepared. Ta mapa ne pomeni obnovljene naprave ali fizicne sprejetosti.",
        "Ciljna identiteta je nepreverjena; izvorne identitete in ocene dokazil so v plan.json.",
        "Zasebni podatki ostanejo v podpisanem izvirnem paketu, loceno sifrirani.",
        "Program ni izvedel zapisov na Pi, Docker gostitelja ali zaslone in ni sprozil samodejnega predvajanja.",
    ]
    for label in sorted(groups):
        lines.extend(("", f"## Cilj: {label}", ""))
        for component_id in sorted(groups[label]):
            title, checklist = _CHECKLISTS[component_id]
            lines.append(f"### {title}")
            lines.extend(f"- {item}" for item in checklist)
            lines.append("")
    lines.extend((
        "## Meje preizkusa",
        "",
        ("Pred fizicnim sprejemom posebej preveri izgubo komunikacije, zastoj ali padec procesa, "
         "ponovni zagon kontrolerja ter izgubo in vrnitev napajanja."),
        "Casovni limiti in fizicni polozaj ventilov ostajajo neznani, dokler niso izmerjeni.",
        "Ob neuspelem potrdilu ali odcitku se ustavi; varnostno pomembnega zapisa ne ponavljaj samodejno.",
        "",
    ))
    return "\n".join(lines)
