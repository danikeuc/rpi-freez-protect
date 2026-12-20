"""Fixture-only signed recovery bundle for offline tests."""

import hashlib
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from freeze_protect.recovery.manifest import canonical_json


def make_bundle(root: Path) -> tuple[Path, Path, bytes]:
    root.mkdir()
    public = []
    for kind in ("hub", "paired_daemon", "node_red", "gateway"):
        name = f"pi/{kind}.bin"
        path = root / "public" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"public-fixture")
        public.append({
            "component_id": "pi_freeze",
            "kind": kind,
            "path": name,
            "size": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
    archive = root / "private.age"
    archive.write_bytes(b"encrypted-fixture")
    data = {
        "schema_version": 1,
        "bundle_id": "fixture-bundle",
        "created_at": "2026-10-20T12:00:00Z",
        "functions": ["freeze"],
        "components": [{
            "id": "pi_freeze",
            "device_id": "pi-a",
            "hardware_model": "Pi 4",
            "source_revision": "a" * 40,
            "capture_method": "fixture",
            "observed_at": "2026-10-20T12:00:00Z",
            "artifact_kinds": ["hub", "paired_daemon", "node_red", "gateway", "environment"],
        }],
        "public_artifacts": public,
        "private_archive": {
            "path": "private.age",
            "size": archive.stat().st_size,
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        },
    }
    raw = canonical_json(data)
    (root / "manifest.json").write_bytes(raw)
    key = Ed25519PrivateKey.generate()
    (root / "manifest.sig").write_bytes(key.sign(raw))
    (root / "receipts").mkdir()
    key_path = root.parent / "fixture-signing.pem"
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(b"fixture-password"),
    ))
    trusted = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return root, key_path, trusted


def make_install_bundle(
    root: Path, *, functions: tuple[str, ...] = ("freeze", "light", "roon"),
    include_gen4: bool = True, embed_trusted_key: bool = False,
) -> tuple[Path, Path, bytes]:
    """Signed multi-component bundle with fixture-only public and encrypted bytes."""
    root.mkdir()
    key = Ed25519PrivateKey.generate()
    trusted = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    definitions = {
        "pi_freeze": ("source-pi", "Pi 4", ("hub", "paired_daemon", "node_red", "gateway", "environment")),
        "pi_light": ("source-pi", "Pi 4", ("light_controller", "light_driver", "camera_integration")),
        "roon_bridge": ("source-nas", "Synology DSM", ("bridge_image", "compose", "bridge_data")),
        "waveshare_dial": ("source-dial", "ESP32-S3 Dial", ("app", "nvs")),
        "gen4_28ct": ("source-gen4", "gen4-ESP32-28CT", ("app",)),
    }
    required = {
        "freeze": ("pi_freeze",),
        "light": ("pi_light",),
        "roon": ("roon_bridge", "waveshare_dial"),
    }
    selected = {component for function in functions for component in required[function]}
    if include_gen4:
        selected.add("gen4_28ct")
    public = []
    components = []
    for component_id in sorted(selected):
        device, model, kinds = definitions[component_id]
        components.append({
            "id": component_id, "device_id": device, "hardware_model": model,
            "source_revision": "a" * 40, "capture_method": "fixture",
            "observed_at": "2026-10-20T12:00:00Z", "artifact_kinds": list(kinds),
        })
        for kind in kinds:
            if kind in {"environment", "bridge_image", "bridge_data", "nvs"}:
                continue
            name = f"{component_id}/{kind}.bin"
            path = root / "public" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = trusted if embed_trusted_key and component_id == "pi_light" and kind == "light_driver" else f"public-{component_id}-{kind}".encode()
            path.write_bytes(payload)
            public.append({
                "component_id": component_id, "kind": kind, "path": name,
                "size": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            })
    archive = root / "private.age"
    archive.write_bytes(b"encrypted-fixture-only")
    raw = canonical_json({
        "schema_version": 1, "bundle_id": "fixture-system", "created_at": "2026-10-20T12:00:00Z",
        "functions": list(functions), "components": components, "public_artifacts": public,
        "private_archive": {
            "path": "private.age", "size": archive.stat().st_size,
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        },
    })
    (root / "manifest.json").write_bytes(raw)
    (root / "manifest.sig").write_bytes(key.sign(raw))
    (root / "receipts").mkdir()
    key_path = root.parent / "installer-fixture-signing.pem"
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(b"fixture-password"),
    ))
    return root, key_path, trusted
