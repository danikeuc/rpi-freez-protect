"""Guided Windows terminal preparation of an offline recovery handoff."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .install_package import prepare_install_package
from .install_plan import InstallPlan, TargetSpec, build_install_plan
from .manifest import required_components, resolve_member
from .pi_import import validate_secure_scratch
from .receipts import grade_component, verify_receipt
from .verify import VerifiedBundle, verify_bundle


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="recovery-installer", description="Prepare a verified public-only offline recovery package",
    )
    parser.add_argument("--bundle", required=True, help="Local signed bundle directory")
    parser.add_argument("--trusted-key", required=True, help="Independently enrolled raw Ed25519 public key")
    parser.add_argument("--output", required=True, help="New local output directory")
    parser.add_argument("--age", help="age executable for interactive private archive verification")
    parser.add_argument("--scratch", help="Encrypted local scratch for temporary private plaintext")
    parser.add_argument("--functions", help="Comma-separated subset: light,freeze,roon")
    parser.add_argument("--targets", help="Strict JSON file of selected replacement targets")
    parser.add_argument("--include-gen4", action="store_true", help="Include the read-only Gen4 display")
    return parser


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _parse_targets(path: Path) -> dict[str, TargetSpec]:
    raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
    if not isinstance(raw, dict) or not raw:
        raise ValueError("target map must be a nonempty object")
    targets = {}
    for component_id, item in raw.items():
        if not isinstance(item, dict) or set(item) != {"label", "hardware_model"}:
            raise ValueError("invalid target fields")
        if not isinstance(item["label"], str) or not isinstance(item["hardware_model"], str):
            raise TypeError("invalid target values")
        targets[component_id] = TargetSpec(component_id, item["label"], item["hardware_model"])
    return targets


def _functions(raw: str) -> tuple[str, ...]:
    values = tuple(item.strip() for item in raw.split(","))
    if not values or any(not item for item in values) or len(values) != len(set(values)):
        raise ValueError("invalid function selection")
    return values


def _show_bundle(bundle: VerifiedBundle) -> None:
    print(f"Paket: {bundle.manifest.bundle_id!a}")
    print(f"Zajeto: {bundle.manifest.created_at!a}")
    print(f"Podpisani manifest SHA-256: {bundle.manifest_sha256}")
    print(f"Funkcije: {', '.join(sorted(bundle.manifest.functions))}")
    receipt_dir = resolve_member(bundle.root, "receipts")
    receipts = [verify_receipt(path, bundle.trusted_key) for path in sorted(receipt_dir.glob("*.json"))]
    for component in sorted(bundle.manifest.components, key=lambda item: item.id):
        grade = grade_component(bundle, receipts, component.id, component.device_id)
        print(f"  {component.id}: {grade}; vir={component.device_id!a}")


def _guided(bundle: VerifiedBundle, include_gen4: bool) -> tuple[tuple[str, ...], dict[str, TargetSpec], bool]:
    _show_bundle(bundle)
    functions = _functions(input("Izberi funkcije (locene z vejico): "))
    if set(functions) - set(bundle.manifest.functions):
        raise ValueError("function absent")
    selected = {
        component for function in functions
        for component in required_components(bundle.manifest.schema_version, function)
    }
    if "gen4_28ct" in {component.id for component in bundle.manifest.components} and not include_gen4:
        answer = input("Dodam Gen4 samo za prikaz? (da/NE): ").strip().casefold()
        if answer not in {"", "ne", "da"}:
            raise ValueError("invalid display choice")
        include_gen4 = answer == "da"
    if include_gen4:
        selected.add("gen4_28ct")
    by_id = {component.id: component for component in bundle.manifest.components}
    targets = {}
    for component_id in sorted(selected):
        component = by_id[component_id]
        print(f"Cilj {component_id}; izvorni model={component.hardware_model!a}")
        label = input("  Oznaka nove naprave: ").strip()
        model = input("  Tocen model nove naprave: ")
        targets[component_id] = TargetSpec(component_id, label, model)
    return functions, targets, include_gen4


def _review(plan: InstallPlan) -> bool:
    print("Pregled offline priprave:")
    print(f"  Funkcije: {', '.join(plan.functions)}")
    for component in plan.components:
        print(
            f"  {component['id']}: vir={component['source_device_id']!a} "
            f"({component['source_hardware_model']!a}) -> "
            f"cilj={component['target_label']!a} "
            f"({component['target_hardware_model']!a}); "
            f"dokazila={component['grade']}; identiteta cilja=unverified"
        )
    print(f"  Zasebne vrste: {', '.join(plan.private_kinds) or 'brez'}")
    print("  Nereseno: nova naprava, obnovitev in fizicna sprejetost niso preverjene.")
    return input("Pripravim javni paket? (DA/ne): ").strip() == "DA"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if (args.functions is None) != (args.targets is None):
        print("Napaka: izbira zahteva --functions in --targets skupaj.", file=sys.stderr)
        return 2
    try:
        bundle_path = Path(args.bundle)
        trusted_path = Path(args.trusted_key)
        if trusted_path.resolve(strict=True).is_relative_to(bundle_path.resolve(strict=True)):
            raise ValueError("trusted key is inside bundle")
        trusted = trusted_path.read_bytes()
        if len(trusted) != 32:
            raise ValueError("invalid trusted public key")
        bundle = verify_bundle(bundle_path, trusted)
    except Exception:  # noqa: BLE001 - never echo untrusted verifier errors or paths
        print("Napaka: preverjanje podpisanega paketa ni uspelo.", file=sys.stderr)
        return 2
    try:
        if args.functions is None:
            functions, targets, include_gen4 = _guided(bundle, args.include_gen4)
        else:
            functions = _functions(args.functions)
            targets = _parse_targets(Path(args.targets))
            include_gen4 = args.include_gen4
        plan = build_install_plan(bundle, functions, targets, include_gen4=include_gen4)
        if args.functions is None and not _review(plan):
            print("Priprava preklicana.")
            return 1
    except Exception:  # noqa: BLE001 - input and manifest errors stay redacted
        print("Napaka: neveljavna izbira funkcij ali ciljnih naprav.", file=sys.stderr)
        return 2
    try:
        temporary_root = None
        if plan.private_kinds:
            if not args.scratch:
                raise ValueError("secure scratch required")
            temporary_root = validate_secure_scratch(Path(args.scratch), bundle.root)
        output = prepare_install_package(
            bundle, plan, Path(args.output), Path(args.age) if args.age else None,
            temporary_root=temporary_root,
        )
    except Exception:  # noqa: BLE001 - age and I/O errors may contain credentials
        print("Napaka: zasebno preverjanje ali priprava ni uspela; izhod ni objavljen.", file=sys.stderr)
        return 2
    print(f"Pripravljeno: {str(output)!a} (offline_prepared)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
