"""HTTP/1.0 ASGI requests, a fake control clock and the simulated actuator."""

import hashlib
import json
import os
import runpy
import secrets
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from freeze_protect.api.app import create_app
from freeze_protect.domain.models import ControlMode
from freeze_protect.persistence.weather import SQLiteWeatherStore

ROUTE = "/api/v1/display/observation"


def new_reader(reader_id):
    token = "g4r_" + secrets.token_hex(32)
    return token, {
        "id": reader_id,
        "sha256": hashlib.sha256(token.encode()).hexdigest(),
        "scopes": ["status"],
    }


def headers(token):
    return {
        "X-Gen4-Token": token,
        "X-Gen4-Request": secrets.token_hex(8),
        "Cache-Control": "no-store",
    }


def inventory(*readers):
    return json.dumps({"version": 1, "readers": list(readers)})


@pytest.fixture
def local_weather_identity(monkeypatch):
    if os.name == "nt":
        # Directory fsync belongs to the Linux persistence suite.
        def create_test_identity(store, identity):
            store._sentinel_path.write_text(identity, encoding="ascii")

        monkeypatch.setattr(
            SQLiteWeatherStore, "_create_identity", create_test_identity
        )


def http10_client(app):
    async def http10(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "http_version": "1.0"}
        await app(scope, receive, send)

    return TestClient(http10)


@pytest.fixture
def bench(tmp_path, local_weather_identity):
    path = tmp_path / "readers.json"
    token, reader = new_reader("bench01")
    path.write_text(inventory(reader), encoding="utf-8")
    clock = Mock(return_value=100.0)
    app = create_app(
        tmp_path / "bench.db",
        "admin",
        "display",
        True,
        weather_settings_token="weather",
        node_red_token="bridge",
        gen4_readers_file=path,
        run_background=False,
        control_mode=ControlMode.MANUAL_TIMED,
        monotonic_clock=clock,
    )

    with http10_client(app) as client:
        yield app, client, token, reader, path, clock


def test_wire_contract_freshness_and_request_start_budget(bench):
    app, client, token, _, _, clock = bench
    clock.return_value += 42.1251
    sent = headers(token)
    client_start_ms = 70000
    response = client.get(ROUTE, headers=sent)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert int(response.headers["content-length"]) == len(response.content)
    assert response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert payload == {
        "mode": "manual_timed",
        "command": "DRAIN",
        "state": "MANUAL_DRAIN",
        "reason": "manual_idle",
        "remaining_seconds": 0,
        "action": "TIMED_SHOWER",
        "action_enabled": False,
        "request_id": sent["X-Gen4-Request"],
        "decision_age_ms": 42126,
        "valid_for_ms": 2874,
    }

    # Software client oracle: the budget includes elapsed transit and render queue time.
    def usable(poll_id, render_ms):
        return (
            payload["request_id"] == poll_id
            and 0 <= render_ms - client_start_ms < payload["valid_for_ms"]
        )

    received_ms = client_start_ms + 2000
    assert usable(sent["X-Gen4-Request"], received_ms + 873)
    assert not usable(sent["X-Gen4-Request"], received_ms + 874)
    assert not usable(headers(token)["X-Gen4-Request"], received_ms)
    for now in (144.9985, 144.9995, 145, 190):
        clock.return_value = now
        response = client.get(ROUTE, headers=headers(token))
        if now == 144.9985:
            assert response.json()["valid_for_ms"] == 1
        else:
            assert response.status_code == 503
            assert set(response.json()) == {"detail"}
    app.state.control_service.run_cycle()
    assert client.get(ROUTE, headers=headers(token)).json()["valid_for_ms"] == 5000


def test_timer_floor_and_failed_reads_do_not_actuate_or_issue_nonce(bench, monkeypatch):
    app, client, token, _, _, clock = bench
    service = app.state.control_service
    service.start_timed_shower(60)
    clock.return_value = 130
    service.run_cycle()
    driver = app.state.relay_driver
    before_commands = driver.commands.copy()
    with monkeypatch.context() as m:

        def unexpected(*args, **kwargs):
            pytest.fail("observation called a control or adapter path")

        for name in (
            "status",
            "weather_status",
            "weather_action_guard",
            "_finish_timed_shower",
        ):
            m.setattr(service, name, unexpected)
        m.setattr(app.state.weather_action_gate, "status", unexpected)
        m.setattr(driver, "command", unexpected)
        before = vars(service).copy()
        clock.return_value = 159.0015
        payload = client.get(ROUTE, headers=headers(token)).json()
        assert payload["remaining_seconds"] == 1
        assert payload["valid_for_ms"] == 998
        for now in (159.9995, 160, 180, 129, float("inf"), float("nan")):
            clock.return_value = now
            response = client.get(ROUTE, headers=headers(token))
            assert response.status_code == 503
            assert set(response.json()) == {"detail"}
            assert response.headers["cache-control"] == "no-store"
        clock.side_effect = RuntimeError("unavailable clock")
        try:
            assert client.get(ROUTE, headers=headers(token)).status_code == 503
        finally:
            clock.side_effect = None
        assert vars(service) == before
        assert driver.commands == before_commands
    service.handle_persistence_failure()
    clock.return_value = 131
    assert client.get(ROUTE, headers=headers(token)).status_code == 503


def test_atomic_replacement_and_removal_revoke_on_next_poll(bench):
    _, client, token, reader, path, _ = bench
    new_token, second = new_reader("bench02")
    path.write_text(inventory(reader, second))
    assert client.get(ROUTE, headers=headers(token)).status_code == 200
    replacement = path.with_suffix(".new")
    replacement.write_text(inventory(second))
    replacement.replace(path)
    assert client.get(ROUTE, headers=headers(token)).status_code == 401
    assert client.get(ROUTE, headers=headers(new_token)).status_code == 200
    path.unlink()
    assert client.get(ROUTE, headers=headers(new_token)).status_code == 401


def test_invalid_inventory_denies_even_a_preceding_valid_match(bench):
    _, client, token, reader, path, _ = bench
    _, other = new_reader("bench02")
    good = inventory(reader)
    invalid = [
        "{}",
        "[]",
        "null",
        "{",
        good + " " * 16384,
        good.replace('"version": 1', '"version": true'),
        good.replace('"version": 1', '"version": 1.0'),
        good.replace('"version": 1', '"version": 2'),
        good.replace('"version": 1', '"version": 1, "version": 1'),
        good.replace('"version": 1', '"version": 1, "extra": 0'),
        good.replace('"readers": [', '"readers": null, "readers": ['),
        good.replace('"id":', '"id": "duplicated", "id":'),
        inventory(reader, dict(other, id=reader["id"])),
        inventory(reader, dict(other, sha256=reader["sha256"])),
        inventory(reader, dict(other, id="")),
        inventory(reader, dict(other, scopes=["status", "start"])),
        inventory(reader, dict(other, scopes="status")),
        inventory(reader, dict(other, token=token)),
        inventory(reader, dict(other, sha256=token)),
        inventory(reader, dict(other, sha256="F" * 64)),
        inventory(reader, {"id": "other", "scopes": ["status"]}),
    ]
    for legacy in ("admin", "display", "weather", "bridge"):
        overlap = hashlib.sha256(legacy.encode()).hexdigest()
        invalid.append(inventory(reader, dict(other, sha256=overlap)))
    for contents in invalid:
        path.write_text(contents, encoding="utf-8")
        response = client.get(ROUTE, headers=headers(token))
        assert response.status_code == 401
        assert token not in response.text


def test_ambiguous_malformed_or_legacy_requests_denied(bench):
    app, client, token, _, _, _ = bench
    valid = headers(token)
    for name in valid:
        missing = valid.copy()
        del missing[name]
        assert client.get(ROUTE, headers=missing).status_code == 401
        duplicated = [*valid.items(), (name.lower(), valid[name])]
        assert client.get(ROUTE, headers=duplicated).status_code == 401
    for name, value in [
        ("X-Gen4-Token", token.upper()),
        ("X-Gen4-Token", token[:-1]),
        ("X-Gen4-Token", new_reader("unknown")[0]),
        ("X-Gen4-Token", token + "0"),
        ("X-Gen4-Request", "0" * 15),
        ("X-Gen4-Request", "A" * 16),
        ("X-Gen4-Request", "f" * 17),
        ("Cache-Control", "public"),
        ("Authorization", "Bearer display"),
        ("X-Admin-Token", "admin"),
        ("X-Display-Token", "display"),
        ("X-Weather-Settings-Token", "weather"),
        ("Proxy-Authorization", "Basic ignored"),
        ("Cookie", "session=ignored"),
    ]:
        response = client.get(ROUTE, headers={**valid, name: value})
        assert response.status_code == 401
        assert token not in response.text
    assert client.get(ROUTE + "?id=test", headers=valid).status_code == 401
    assert TestClient(app).get(ROUTE, headers=valid).status_code == 401  # HTTP/1.1
    for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD"):
        assert client.request(method, ROUTE, headers=valid).status_code == 405


def test_reader_rejected_on_every_protected_legacy_route_and_action(bench):
    app, client, token, _, _, _ = bench
    before = app.state.relay_driver.commands.copy()
    for route in app.routes:
        if not route.path.startswith("/api/v1/") or route.path == ROUTE:
            continue
        for method in route.methods:
            for name in (
                "X-Gen4-Token",
                "X-Display-Token",
                "X-Admin-Token",
                "X-Weather-Settings-Token",
            ):
                response = client.request(method, route.path, headers={name: token})
                assert response.status_code == 401, (method, route.path, name)
    assert app.state.relay_driver.commands == before
    assert (
        client.get("/api/v1/status", headers={"X-Admin-Token": "admin"}).status_code
        == 200
    )
    legacy = client.get(
        "/api/v1/display/status", headers={"X-Display-Token": "display"}
    )
    assert legacy.status_code == 200
    assert legacy.json()["action_enabled"] is True
    assert "valid_for_ms" not in legacy.json()


@pytest.mark.parametrize("configured", [True, False])
def test_startup_optional_reader_path(tmp_path, configured, local_weather_identity):
    path = tmp_path / "synthetic.json"
    token, reader = new_reader("bench01")
    path.write_text(inventory(reader))
    env = {
        "FREEZE_PROTECT_DB_PATH": str(tmp_path / "startup.db"),
        "FREEZE_PROTECT_DEVELOPMENT_MODE": "1",
    }
    if configured:
        env["FREEZE_PROTECT_GEN4_READERS_FILE"] = str(path)
    with patch.dict(os.environ, env, clear=True):
        app = runpy.run_module("freeze_protect.main")["app"]
    # Exercise the actual startup factory without starting the background loop.
    client = http10_client(app)
    assert client.get(ROUTE, headers=headers(token)).status_code == (
        503 if configured else 401
    )
    app.state.control_service.startup()
    assert client.get(ROUTE, headers=headers(token)).status_code == (
        200 if configured else 401
    )


def test_reader_headers_cannot_enter_health_or_mixed_legacy_routes(bench, monkeypatch):
    app, client, token, _, _, clock = bench
    assert client.get("/health").status_code == 200
    service = app.state.control_service
    service.start_timed_shower(60)
    clock.return_value += 60
    issued = app.state.relay_driver.commands.copy()

    def unexpected(*args, **kwargs):
        pytest.fail("reader request entered a legacy control path")

    with monkeypatch.context() as m:
        m.setattr(service, "status", unexpected)
        m.setattr(service, "_finish_timed_shower", unexpected)
        m.setattr(app.state.relay_driver, "command", unexpected)
        for credentials in (
            headers(token),
            {"X-Gen4-Request": "a" * 16},
            {"X-Display-Token": token},
            {"Authorization": "Bearer " + token},
            {**headers(token), "X-Admin-Token": "admin", "X-Display-Token": "display"},
        ):
            for path in ("/health", "/api/v1/display/status", "/api/v1/status"):
                response = client.get(path, headers=credentials)
                assert response.status_code == 401
                assert response.headers["cache-control"] == "no-store"
                assert token not in response.text
        assert client.get(ROUTE, headers=headers(token)).status_code == 503
    assert app.state.relay_driver.commands == issued
