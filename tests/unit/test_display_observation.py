from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from freeze_protect.adapters.simulation import SimulatedActuatorDriver
from freeze_protect.api.display_observation import display_observation_payload
from freeze_protect.application.service import ControlService
from freeze_protect.domain.models import (
    ControlMode,
    SafetySettings,
    SensorHealth,
    TemperatureReading,
)
from freeze_protect.domain.weather import WeatherControlRecord


def build_service(mode, *, duration=600):
    ports = Mock()
    now = datetime(2026, 12, 20, tzinfo=UTC)
    ports.clock.return_value = now
    ports.sensor.read.return_value = TemperatureReading(None, now, SensorHealth.INVALID)
    ports.forecast_store.load.return_value = None
    ports.driver.command.side_effect = SimulatedActuatorDriver().command
    record = WeatherControlRecord(user_off=True)
    ports.weather_store.load.return_value = record
    ports.weather_store.recover_interrupted.return_value = record
    ports.coordinator.store = ports.weather_store
    elapsed = Mock(return_value=100.0)
    service = ControlService(
        mode=mode, settings=SafetySettings(timed_shower_default_s=duration),
        clock=ports.clock, monotonic_clock=elapsed,
        temperature_source=ports.sensor, actuator_driver=ports.driver,
        forecast_store=ports.forecast_store, forecast_client=ports.forecast_client,
        event_store=ports.events, weather_store=ports.weather_store,
        weather_coordinator=ports.coordinator,
    )
    return service, ports, elapsed


def observe(service, ports, monkeypatch):
    ports.reset_mock()
    with monkeypatch.context() as patch:
        for name in ("status", "weather_status", "weather_action_guard", "_finish_timed_shower"):
            patch.setattr(service, name, getattr(ports, name))
        before = vars(service).copy()
        payload = display_observation_payload(service.observe_display())
        assert vars(service) == before
        assert ports.mock_calls == []
    return payload


@pytest.mark.parametrize(("mode", "state", "reason"), [
    (ControlMode.MANUAL_TIMED, "MANUAL_DRAIN", "manual_idle"),
    (ControlMode.WEATHER_ASSISTED, "MANUAL_DRAIN", "user_off"),
    (ControlMode.AUTOMATIC, "FROST_PROTECTION", "sensor_pending"),
])
def test_idle_observation_is_only_the_display_contract(mode, state, reason, monkeypatch):
    service, ports, _ = build_service(mode)
    assert observe(service, ports, monkeypatch) is None  # No startup decision yet.
    service.startup()
    assert observe(service, ports, monkeypatch) == {
        "mode": mode.value, "command": "DRAIN", "state": state, "reason": reason,
        "remaining_seconds": 0, "action": "TIMED_SHOWER", "action_enabled": False,
    }


def test_timer_observation_never_expires_or_renews_a_command(monkeypatch):
    service, ports, elapsed = build_service(ControlMode.MANUAL_TIMED)
    service.startup()
    service.start_timed_shower(60)
    elapsed.return_value += 30
    service.run_cycle()
    elapsed.return_value = 158.75
    assert observe(service, ports, monkeypatch) == {
        "mode": "manual_timed", "command": "SUPPLY", "state": "TIMED_SHOWER",
        "reason": "timed_shower_active", "remaining_seconds": 2,
        "action": "CLOSE_NOW", "action_enabled": False,
    }
    for now in (160, 161, float("nan"), 99):
        elapsed.return_value = now
        assert observe(service, ports, monkeypatch) is None


def test_long_nonmanual_timer_matches_gen4(monkeypatch):
    service, ports, elapsed = build_service(ControlMode.AUTOMATIC, duration=1800)
    service.startup()
    service.start_timed_shower()
    assert observe(service, ports, monkeypatch)["remaining_seconds"] == 1800
    elapsed.return_value += 1199
    assert observe(service, ports, monkeypatch) is None  # The producer missed its cycles.
    service.run_cycle()
    assert observe(service, ports, monkeypatch)["remaining_seconds"] == 601
    elapsed.return_value += 1
    assert observe(service, ports, monkeypatch)["remaining_seconds"] == 600
    service._timed_shower_monotonic_deadline = None
    assert observe(service, ports, monkeypatch) is None


@pytest.mark.parametrize("bad_clock", [float("nan"), float("inf"), -1, True, None, OSError()])
def test_invalid_publication_clock_only_disables_observation(bad_clock, monkeypatch):
    service, ports, elapsed = build_service(ControlMode.MANUAL_TIMED)
    if isinstance(bad_clock, Exception):
        elapsed.side_effect = bad_clock
    else:
        elapsed.return_value = bad_clock
    assert service.startup().reason == "manual_idle"
    elapsed.side_effect = None
    elapsed.return_value = 100
    assert observe(service, ports, monkeypatch) is None
    service.run_cycle()
    assert observe(service, ports, monkeypatch)["reason"] == "manual_idle"


def test_reversed_publication_clock_does_not_replace_valid_time(monkeypatch):
    service, ports, elapsed = build_service(ControlMode.MANUAL_TIMED)
    service.startup()
    elapsed.return_value = 99
    assert observe(service, ports, monkeypatch) is None
    service.run_cycle()
    elapsed.return_value = 101
    assert observe(service, ports, monkeypatch) is None
    service.run_cycle()
    assert observe(service, ports, monkeypatch)["command"] == "DRAIN"


def test_fault_with_drain_decision_is_unavailable(monkeypatch):
    service, ports, _ = build_service(ControlMode.MANUAL_TIMED)
    service.startup()
    service.handle_persistence_failure()
    assert observe(service, ports, monkeypatch) is None


@pytest.mark.parametrize(("mode", "limit"), [
    (ControlMode.MANUAL_TIMED, 600),
    (ControlMode.WEATHER_ASSISTED, 1800),
    (ControlMode.AUTOMATIC, 1800),
])
def test_wire_countdown_limits(mode, limit):
    service, _, _ = build_service(ControlMode.MANUAL_TIMED)
    service.startup()
    idle = service.observe_display()
    assert display_observation_payload(replace(idle, remaining_seconds=1)) is None
    service.start_timed_shower(600)
    active = replace(service.observe_display(), mode=mode, remaining_seconds=limit)
    assert display_observation_payload(active)["remaining_seconds"] == limit
    for invalid in (limit + 1, -1, True):
        assert display_observation_payload(replace(active, remaining_seconds=invalid)) is None
