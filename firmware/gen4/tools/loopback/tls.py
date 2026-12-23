"""Loopback only. No app lifespan, controller cycles, persistent credentials or device I/O."""

import asyncio
import hashlib
import ipaddress
import json
import secrets
import socket
import ssl
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from freeze_protect.adapters.simulation import SimulatedActuatorDriver
from freeze_protect.api.app import create_app
from freeze_protect.api.gen4_readers import OBSERVATION_PATH
from freeze_protect.domain.models import (
    ActuatorCommand,
    ControllerState,
    ControlMode,
    Decision,
)

ROOT = Path(__file__).resolve().parents[4]
GATEWAY = ROOT / "deployment/nginx/freeze-protect-gen4.conf"
HOST = "10.0.0.2"  # Certificate identity only. All TCP sockets use numeric loopback.
LOCAL = "127.0.0.1"
PEM = serialization.Encoding.PEM


def certificate(subject, signer=None, *, san=HOST, days=(-1, 1)):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, subject)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(signer[0].subject if signer else name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now + timedelta(days=days[0]))
        .not_valid_after(now + timedelta(days=days[1]))
        .add_extension(x509.BasicConstraints(ca=not signer, path_length=None), True)
    )
    if signer:
        alt = x509.IPAddress(ipaddress.ip_address(san)) if san else x509.DNSName(HOST)
        cert = cert.add_extension(x509.SubjectAlternativeName([alt]), False)
    return cert.sign(signer[1] if signer else key, hashes.SHA256()), key


@contextmanager
def gateway(folder, nginx, upstream, root, *, tls12=False, **kwargs):
    leaf, key = certificate(HOST, root, **kwargs)
    (folder / "leaf.pem").write_bytes(leaf.public_bytes(PEM))
    (folder / "key.pem").write_bytes(
        key.private_bytes(
            PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    with socket.socket() as reserve:
        reserve.bind((LOCAL, 0))
        port = reserve.getsockname()[1]
    config = GATEWAY.read_text()
    if tls12:
        assert "ssl_protocols TLSv1.2 TLSv1.3;" in config
        config = config.replace(
            "ssl_protocols TLSv1.2 TLSv1.3;", "ssl_protocols TLSv1.2;"
        )
    for old, new in [
        ("127.0.0.1:8444", f"{LOCAL}:{port}"),
        ("127.0.0.1:8000", f"{LOCAL}:{upstream}"),
        ("/etc/freeze-protect/gen4/hub-chain.pem", "leaf.pem"),
        ("/etc/freeze-protect/gen4/hub-key.pem", "key.pem"),
    ]:
        assert config.count(old) == 1
        config = config.replace(old, new)
    # Distribution packages may hard-code /var paths even with a private -p.
    # Keep every enabled module's temporary files inside this test's prefix.
    build = subprocess.run([nginx, "-V"], capture_output=True, check=True, timeout=5)
    flags = (build.stderr + build.stdout).split()
    directives = ["access_log off;", "client_body_temp_path body;"]
    for module in ("proxy", "fastcgi", "uwsgi", "scgi"):
        if f"--without-http_{module}_module".encode() not in flags:
            directives.append(f"{module}_temp_path {module};")
    (folder / "nginx.conf").write_text(
        "daemon off; master_process off; pid nginx.pid; error_log stderr crit;\n"
        "events {}\nhttp {\n" + "\n".join(directives) + "\n" + config + "}\n"
    )
    args = [nginx, "-e", "stderr", "-p", str(folder), "-c", "nginx.conf"]
    subprocess.run([*args, "-t", "-q"], check=True, timeout=5)
    proc = subprocess.Popen(args)
    try:
        until = time.monotonic() + 5
        while True:
            assert proc.poll() is None and time.monotonic() < until
            with socket.socket() as probe:
                if probe.connect_ex((LOCAL, port)) == 0:
                    break
            time.sleep(0.02)
        yield port
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def run(folder, nginx, binary):
    inventory = folder / "readers.json"
    first, other = ("g4r_" + secrets.token_hex(32) for _ in range(2))

    def allow(*keys):
        inventory.write_text(
            json.dumps(
                {
                    "version": 1,
                    "readers": [
                        {
                            "id": f"test{i}",
                            "scopes": ["status"],
                            "sha256": hashlib.sha256(k.encode()).hexdigest(),
                        }
                        for i, k in enumerate(keys)
                    ],
                }
            )
        )

    allow(first, other)
    now = [128.0]
    app = create_app(
        database_path=folder / "fixture.sqlite",
        development_mode=True,
        admin_token=secrets.token_hex(32),
        display_token=secrets.token_hex(32),
        control_mode=ControlMode.MANUAL_TIMED,
        run_background=False,
        monotonic_clock=lambda: now[0],
        gen4_readers_file=inventory,
    )
    driver = app.state.relay_driver
    assert type(driver) is SimulatedActuatorDriver
    service = app.state.control_service
    # Seed only the in-memory publication. No startup or shutdown action.
    service._last_decision = Decision(
        ControllerState.MANUAL_DRAIN, ActuatorCommand.DRAIN, "manual_idle"
    )
    service._last_command = service._last_decision.command
    service._state = service._last_decision.state
    service._decision_published_at = service._publication_high_water = now[0]
    initial = vars(service).copy()
    requests = []
    fault = None

    async def record(scope, receive, send):
        assert scope["path"] == OBSERVATION_PATH and scope["method"] == "GET"
        assert scope["http_version"] == "1.0" and not scope["query_string"]

        async def capture(message):
            if message["type"] == "http.response.start":
                requests.append(message["status"])
                assert dict(message["headers"])[b"cache-control"] == b"no-store"
                if fault == "cacheable":
                    message["headers"] = [
                        (k, b"public" if k == b"cache-control" else v)
                        for k, v in message["headers"]
                    ]
                if fault == "redirect":
                    message["status"] = 302
                    message["headers"].append((b"location", OBSERVATION_PATH.encode()))
            elif message["type"] == "http.response.body":
                if fault == "slow":
                    await asyncio.sleep(0.2)
                if fault == "mismatch":
                    rid = dict(scope["headers"])[b"x-gen4-request"]
                    wrong = (b"0" if rid[:1] != b"0" else b"1") + rid[1:]
                    message["body"] = message["body"].replace(rid, wrong)
            await send(message)

        await app(scope, receive, capture)

    root = certificate("Temporary Hub CA", days=(-30, 30))
    ca = folder / "hub.pem"
    ca.write_bytes(root[0].public_bytes(PEM))
    wrong = folder / "other.pem"
    wrong.write_bytes(certificate("Temporary Manager CA")[0].public_bytes(PEM))
    empty = folder / "empty.pem"
    empty.write_bytes(b"")
    sock = socket.socket()
    sock.bind((LOCAL, 0))
    upstream = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            record,
            host=LOCAL,
            port=upstream,
            lifespan="off",
            access_log=False,
            proxy_headers=False,
            ws="none",
            log_level="error",
        )
    )
    worker = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    total = 0

    def check(label, code, *, show=False, key=first, trust=ca, mode="normal"):
        nonlocal total
        for client in ("ordinary", "managed"):
            index = len(requests)
            result = subprocess.run(
                [binary, str(port), secrets.token_hex(8), client, trust, mode],
                input=key + "\n",
                text=True,
                stdout=subprocess.PIPE,
                timeout=5,
                check=True,
            )
            frame = result.stdout.strip().split("|")
            assert requests[index:] == ([] if code is None else [code]), (
                label,
                client,
                requests[index:],
                frame,
            )
            assert "SAMO PRIKAZ" in frame and "Polozaj ventilov ni merjen." in frame
            if show:
                assert "UKAZ: DRAIN" in frame and any(
                    s.startswith("Preostalo ") for s in frame
                )
            else:
                unavailable = (
                    "NI POVEZAVE" if client == "ordinary" else "STANJE NI NA VOLJO"
                )
                assert unavailable in frame and not any(
                    s.startswith(("UKAZ:", "Preostalo ")) for s in frame
                )
            assert not spy.called and vars(service) == initial
            total += 1
        print(
            "PASS both",
            label,
            code or "no HTTP",
            "display" if show else "hidden",
            flush=True,
        )

    def restrictions():
        ctx = ssl.create_default_context(cafile=ca)
        for method, path, extra, expected in [
            ("GET", "/unavailable", "", 404),
            ("HEAD", OBSERVATION_PATH, "", 405),
            ("POST", OBSERVATION_PATH, "", 405),
            ("GET", OBSERVATION_PATH + "?x=1", "", 400),
            ("GET", OBSERVATION_PATH, "Content-Length: 1\r\n", 400),
            ("GET", OBSERVATION_PATH, f"X-Gen4-Token: {first}\r\n", 401),
            ("GET", OBSERVATION_PATH, "Authorization: Bearer synthetic\r\n", 401),
        ]:
            index = len(requests)
            with (
                socket.create_connection((LOCAL, port), timeout=3) as raw,
                ctx.wrap_socket(raw, server_hostname=HOST) as tls,
            ):
                tls.sendall(
                    (
                        f"{method} {path} HTTP/1.0\r\nHost: {HOST}\r\n"
                        f"X-Gen4-Token: {first}\r\nX-Gen4-Request: {secrets.token_hex(8)}\r\n"
                        f"Cache-Control: no-store\r\n{extra}\r\n"
                    ).encode()
                )
                with tls.makefile("rb") as response:
                    status = int(response.readline(256).split()[1])
            assert status == expected, (method, path, status, expected)
            assert requests[index:] == ([401] if expected == 401 else [])
        print("PASS 7 ingress restrictions")

    with patch.object(
        driver, "command", side_effect=AssertionError("unexpected driver call")
    ) as spy:
        worker.start()
        try:
            until = time.monotonic() + 5
            while not server.started and time.monotonic() < until and worker.is_alive():
                time.sleep(0.01)
            assert server.started
            with gateway(folder, nginx, upstream, root, tls12=True) as port:
                check("TLS 1.2", 200, show=True)
            with gateway(folder, nginx, upstream, root) as port:
                check("trusted", 200, show=True)
                check("wrong CA", None, trust=wrong)
                check("no CA", None, trust=empty)
                for mode in ("unsynced", "early", "late"):
                    check(mode, None, mode=mode)
                check("clock lost before paint", 200, mode="clock-lost")
                check("expiry at paint", 200, mode="expired-at-paint")
                for fault in ("redirect", "mismatch", "cacheable"):
                    check(fault, 200)
                fault = None
                allow(other)
                check("revoked", 401)
                check("other reader unaffected", 200, key=other, show=True)
                allow(first, other)
                now[0] = 172.875
                check("125 ms remaining", 200, show=True)
                fault = "slow"
                check("expired in transit", 200)
                fault = None
                now[0] = 173.0
                check("45 s cutoff", 503)
                check("independent reader, still stale", 503, key=other)
                restrictions()
            expired_root = certificate("Expired root", days=(-30, -2))
            expired_ca = folder / "expired-ca.pem"
            expired_ca.write_bytes(expired_root[0].public_bytes(PEM))
            with gateway(folder, nginx, upstream, expired_root) as port:
                check("expired CA", None, trust=expired_ca)
            for label, kwargs in [
                ("wrong IP", {"san": "10.0.0.3"}),
                ("numeric DNS name only", {"san": None}),
                ("expired", {"days": (-3, -1)}),
                ("not yet valid", {"days": (1, 3)}),
            ]:
                with gateway(folder, nginx, upstream, root, **kwargs) as port:
                    check(label, None)
        finally:
            server.should_exit = True
            worker.join(timeout=5)
            sock.close()
        assert not worker.is_alive() and not spy.called
        assert not driver.commands and not driver.actions and vars(service) == initial
        print(total, "TLS client cases, 0 driver calls, unchanged controller state")


if __name__ == "__main__":
    if sys.flags.optimize or len(sys.argv) != 3:
        raise SystemExit(
            "Use unoptimized Python, an nginx binary and the compiled TLS probe."
        )
    with TemporaryDirectory() as directory:
        run(Path(directory), sys.argv[1], str(Path(sys.argv[2]).resolve()))
