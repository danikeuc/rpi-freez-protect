"""Workstation-only cross-check. Synthetic factory, ephemeral storage, loopback only."""

import hashlib
import json
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import uvicorn

from freeze_protect.adapters.simulation import SimulatedActuatorDriver
from freeze_protect.api.app import create_app
from freeze_protect.domain.models import ControlMode


def run(binary: Path, folder: Path, mode: ControlMode, client):
    if sys.flags.optimize or not binary.is_file():
        raise ValueError("Expected unoptimized Python and a local test executable")
    inventory = folder / "readers.json"
    first, second = ("g4r_" + secrets.token_hex(32) for i in range(2))

    def allow(*keys):
        records = [
            {
                "id": name,
                "sha256": hashlib.sha256(key.encode()).hexdigest(),
                "scopes": ["status"],
            }
            for name, key in keys
        ]
        temp = inventory.with_suffix(".tmp")
        temp.write_text(
            json.dumps({"version": 1, "readers": records}), encoding="utf-8"
        )
        temp.replace(inventory)

    allow(("bench01", first), ("bench02", second))
    timer = [128.0]
    app = create_app(
        database_path=folder / "test.sqlite",
        admin_token=secrets.token_hex(32),
        display_token=secrets.token_hex(32),
        development_mode=True,
        control_mode=mode,
        weather_settings_token=secrets.token_hex(32),
        run_background=False,
        monotonic_clock=lambda: timer[0],
        gen4_readers_file=inventory,
    )
    svc = app.state.control_service
    actuator = app.state.relay_driver
    assert type(actuator) is SimulatedActuatorDriver
    requests = []

    async def record(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)

        async def capture(message):
            if message["type"] == "http.response.start":
                headers = dict(message["headers"])
                requests.append(
                    (
                        scope["path"],
                        scope["method"],
                        scope["http_version"],
                        message["status"],
                        headers.get(b"cache-control"),
                    )
                )
            await send(message)

        return await app(scope, receive, capture)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            record,
            host="127.0.0.1",
            port=port,
            log_level="error",
            access_log=False,
            lifespan="on",
            proxy_headers=False,
            ws="none",
        )
    )
    t = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    results = []

    def probe(name, code, expect="unavailable", key=first):
        index = len(requests)
        assert not actuator._fail_for
        before = (list(actuator.commands), list(actuator.actions), vars(svc).copy())
        with patch.object(
            actuator, "command", side_effect=AssertionError("unexpected output")
        ) as spy:
            p = subprocess.run(
                [str(binary), str(port), secrets.token_hex(8), client],
                check=True,
                input=key + "\n",
                capture_output=True,
                text=True,
                timeout=6,
            )
            assert not spy.called
        assert before == (actuator.commands, actuator.actions, vars(svc))
        assert requests[index:] == [
            ("/api/v1/display/observation", "GET", "1.0", code, b"no-store")
        ], (name, requests[index:])
        assert p.returncode == 0 and p.stdout.strip() == expect, (
            name,
            p.returncode,
            p.stdout,
            expect,
        )
        results.append({"case": name, "http": code, "client": expect})

    try:
        until = time.monotonic() + 7
        while not server.started and time.monotonic() < until and t.is_alive():
            time.sleep(0.01)
        assert server.started
        probe("initial", 200, "DRAIN 0 0 5000")
        timer[0] += 30
        probe("no renewal by reading", 200, "DRAIN 0 30000 5000", second)
        timer[0] += 14.875
        probe("125 ms of producer age left", 200, "DRAIN 0 44875 125")
        timer[0] += 0.125
        probe("stale exactly at 45 s", 503)
        timer[0] += 20
        probe("stale for another 20 s", 503)
        svc.run_cycle()
        probe("new decision restores display", 200, "DRAIN 0 0 5000")
        allow(("bench02", second))
        probe("revoked reader", 401)
        probe("other reader unaffected", 200, "DRAIN 0 0 5000", second)
        inventory.write_text("{")
        probe("malformed inventory", 401, key=second)
        inventory.unlink()
        probe("removed inventory", 401, key=second)
        allow(("bench01", first))
        if mode == ControlMode.MANUAL_TIMED:
            svc.start_timed_shower(60)
            probe("simulated one minute", 200, "SUPPLY 60 0 5000")
            timer[0] += 30
            svc.run_cycle()
            timer[0] += 29.75
            probe("250 ms of timer left", 200, "SUPPLY 1 29750 250")
            timer[0] += 0.25
            probe("expired no observer command", 503)
            svc.run_cycle()
            probe("owner of timer only", 200, "DRAIN 0 0 5000")
        assert len(requests) == len(results)
    finally:
        server.should_exit = True
        t.join(timeout=5)
        sock.close()
        assert not t.is_alive()
    return results


if __name__ == "__main__":
    data = {}
    for client in ("ordinary", "managed"):
        for mode in (
            ControlMode.MANUAL_TIMED,
            ControlMode.AUTOMATIC,
            ControlMode.WEATHER_ASSISTED,
            ControlMode.SAFE_DRAIN,
        ):
            with TemporaryDirectory() as td:
                key = client + "_" + mode.value
                data[key] = run(Path(sys.argv[1]).resolve(), Path(td), mode, client)
                print(key, len(data[key]), "passed", flush=True)
    print(sum(map(len, data.values())), "passed, 0 output calls during observations")
    Path(sys.argv[2]).write_text(json.dumps(data, indent=2) + "\n")
