"""Local Pi capture and Windows import; no remote or actuator interfaces."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .pi_capsule import capture_pi, prepare_public_review
from .pi_import import stage_pi_bundle, verify_pi_capsule


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="recovery-pi",
        description="Local Pi console export and Windows encrypted-staging import.",
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    review = verbs.add_parser("review-public", help="Stage public candidates for manual review at the Pi console")
    review.add_argument("--destination", required=True, help="New private local review directory")
    export = verbs.add_parser("export", help="Capture installed state at the local Pi console to external USB")
    export.add_argument("--scratch", required=True, help="Existing private Pi staging directory")
    export.add_argument("--usb-target", required=True, help="New directory on a mounted external USB drive")
    export.add_argument("--age", required=True, help="Pinned age v1.3.2 executable")
    export.add_argument("--public-review", required=True, help="Manually approved review.json from review-public")
    imported = verbs.add_parser("import", help="Verify a USB capsule into encrypted Windows staging")
    imported.add_argument("--capsule", required=True, help="Copied Pi capsule directory")
    imported.add_argument("--scratch", required=True, help="Existing encrypted local scratch directory")
    imported.add_argument("--destination", required=True, help="New staging directory inside scratch")
    imported.add_argument("--age", required=True, help="Pinned age v1.3.2 executable")
    return parser


def _require_pi_console() -> None:
    if (sys.platform != "linux" or os.geteuid() != 0 or not sys.stdin.isatty()
            or any(os.environ.get(name) for name in ("SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT"))):
        raise ValueError("export requires a privileged local Pi console")
    terminal = os.ttyname(sys.stdin.fileno())
    if re.fullmatch(r"/dev/tty[1-9][0-9]*", terminal) is None:
        raise ValueError("export requires a physical local Pi console")


def _require_external_usb(target: Path, scratch: Path) -> None:
    if (not target.parent.is_dir() or target.exists() or target.is_symlink()
            or target.parent.stat().st_dev in {Path("/").stat().st_dev, scratch.stat().st_dev}):
        raise ValueError("USB target must be new and on a separate mounted device")
    mount = subprocess.run(
        ["findmnt", "-no", "SOURCE", "-T", str(target.parent)],
        capture_output=True, text=True, timeout=10, check=True,
    ).stdout.strip()
    transport = subprocess.run(
        ["lsblk", "-no", "TRAN", "-s", mount],
        capture_output=True, text=True, timeout=10, check=True,
    ).stdout.splitlines()
    if not mount.startswith("/dev/") or "usb" not in (line.strip() for line in transport):
        raise ValueError("external USB mount could not be verified")


def _confirm(expected: str, prompt: str) -> None:
    if input(prompt).strip() != expected:
        raise ValueError("operator confirmation missing")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.verb == "review-public":
            _require_pi_console()
            _confirm(
                "DISCONNECTED",
                "Potrdi: 24 V ventilov in breme luci sta fizicno odklopljena; "
                "zahtevani stanji sta DRAIN/OFF. Vpisi DISCONNECTED: ",
            )
            prepare_public_review(Path("/"), Path(args.destination))
            print(json.dumps({"status": "review_required", "export_ready": False}, sort_keys=True))
        elif args.verb == "export":
            _require_pi_console()
            _confirm(
                "DISCONNECTED",
                "Potrdi: 24 V ventilov in breme luci sta fizicno odklopljena; "
                "zahtevani stanji sta DRAIN/OFF. Vpisi DISCONNECTED: ",
            )
            scratch = Path(args.scratch)
            target = Path(args.usb_target)
            _require_external_usb(target, scratch)
            capture_pi(Path("/"), scratch, target, Path(args.age),
                       public_review=Path(args.public_review))
            print(json.dumps({"status": "captured_local", "available_functions": ["freeze"],
                              "restore_tested": False}, sort_keys=True))
        elif args.verb == "import":
            if sys.platform != "win32":
                raise ValueError("import requires Windows")
            _confirm(
                "ENCRYPTED",
                "Potrdi: lokalni scratch je na sifriranem disku izven OneDrive. "
                "Vpisi ENCRYPTED: ",
            )
            verified = verify_pi_capsule(Path(args.capsule), Path(args.age), Path(args.scratch))
            stage_pi_bundle(verified, Path(args.destination), Path(args.age))
            print(json.dumps({
                "status": "staged_not_sealed",
                "available_functions": verified.index["functions"],
                "incomplete_functions": verified.index["incomplete_functions"],
                "restore_tested": False,
            }, sort_keys=True))
        return 0
    except Exception:  # noqa: BLE001 - redact untrusted paths and secret-bearing exception text
        print(json.dumps({"status": "failed", "reason": "local Pi recovery step failed"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
