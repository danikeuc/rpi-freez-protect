"""Verify the dummy-linked ESP32-S3 images from one fresh build directory."""

import argparse
import hashlib
import subprocess
from pathlib import Path

MANAGED = "gen4_28ct_managed"
FIXTURE = "gen4_28ct_test_hub"
OFFLINE = "gen4_28ct_offline"
DUMMY_HUB_CA = b"build-only-invalid-hub-anchor"
STATUS = b"GET /api/v1/display/status HTTP/1.0"
OBSERVATION = (b"GET /api/v1/display/observation HTTP/1.0", b"X-Gen4-Token:",
               b"X-Gen4-Request:", b"Cache-Control: no-store", DUMMY_HUB_CA)
PROFILE = b"GET /v1/devices/self/profile HTTP/1.0"
REPORT = b"POST /v1/devices/self/capabilities HTTP/1.0\r\n"
START = b"/api/v1/display/actions/timed-shower"
DRAIN = b"/api/v1/display/actions/drain"
BUTTONS = (b"DRZI 2s ZA TUS", b"IZPUST")
SERVICE_WRITES = (b"/control\0", b"/api/v1/lights/actions", b"/api/v1/lights/settings",
                  b"/roon/dial/v1/")
TARGETS = {
    "gen4_28": (*OBSERVATION, b"SAMO PRIKAZ"),
    "gen4_28ct": (*OBSERVATION, b"SAMO PRIKAZ"),
    "gen4_28_network_bench": (*OBSERVATION, b"GEN4_NETWORK ms="),
    OFFLINE: (b"OFFLINE PREIZKUS",),
    "gen4_28_bench": (b"GEN4_BENCH_BOOT",),
    "gen4_28_touch_probe": (b"GEN4_TOUCH_PROBE",),
    MANAGED: (PROFILE, REPORT, *OBSERVATION, b"GET /api/v1/lights/status HTTP/1.0",
              b"GET /now_playing?zone_id=", b"SAMO PRIKAZ"),
    FIXTURE: (STATUS, b"X-Display-Token:", b"POST " + START, b"POST " + DRAIN, *BUTTONS,
              b"SIMULACIJA - BREZ VENTILOV"),
}


def verify(target: str, data: bytes) -> None:
    if data[:1] != b"\xe9" or len(data) < 24 or data[12:14] != b"\x09\x00":
        raise ValueError(f"{target}: missing ESP32-S3 image header")
    for marker in TARGETS[target]:
        if marker not in data:
            raise ValueError(f"{target}: missing {marker!r}")

    forbidden = list(SERVICE_WRITES)
    if target != MANAGED:
        forbidden.extend((b"/v1/devices/self/", b"/api/v1/lights/status", b"/now_playing?"))
    if target != FIXTURE:
        forbidden.extend((b"/api/v1/display/status", b"X-Display-Token:",
                          b"/api/v1/display/actions/", START, DRAIN))
    if target not in (OFFLINE, FIXTURE):
        forbidden.extend(BUTTONS)
    if target in (FIXTURE, OFFLINE, "gen4_28_bench", "gen4_28_touch_probe"):
        forbidden.extend((DUMMY_HUB_CA, b"/api/v1/display/observation", b"X-Gen4-Token:", b"X-Gen4-Request:"))
    for marker in forbidden:
        if marker in data:
            raise ValueError(f"{target}: forbidden {marker!r}")

    # Mask only complete allowed request lines. A bare method, another route,
    # or the same allowed prefix with an appended path must still fail.
    allowed = (REPORT,) if target == MANAGED else ()
    if target == FIXTURE:
        allowed = tuple(b"POST " + route + b" HTTP/1.0\r\n" for route in (START, DRAIN))
    for line in allowed:
        data = data.replace(line, b"")
    if b"POST " in data:
        raise ValueError(f"{target}: unexpected POST request")


def verify_symbols(target: str, symbols: str) -> None:
    for marker in ("gen4::send_action(", "(anonymous namespace)::requests"):
        if (marker in symbols) != (target == FIXTURE):
            raise ValueError(f"{target}: unexpected linkage for {marker}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_dir", type=Path)
    parser.add_argument("--nm", required=True, type=Path, help="pinned Xtensa nm executable")
    args = parser.parse_args()
    root = args.build_dir
    hashes = {}
    for target in TARGETS:
        path = root / target / "firmware.bin"
        data = path.read_bytes()
        verify(target, data)
        symbols = subprocess.check_output(
            [str(args.nm), "-C", "--defined-only", str(path.with_suffix(".elf"))],
            text=True,
        )
        verify_symbols(target, symbols)
        digest = hashlib.sha256(data).hexdigest()
        if digest in hashes:
            raise ValueError(f"{target}: duplicate image from {hashes[digest]}")
        hashes[digest] = target
        print(f"{target} {len(data)} bytes sha256={digest}")


if __name__ == "__main__":
    main()
