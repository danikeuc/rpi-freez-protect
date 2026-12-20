from freeze_protect.application.service import ControlObservation
from freeze_protect.domain.models import ActuatorCommand, ControllerState, ControlMode


def display_observation_payload(
    observation: ControlObservation | None,
) -> dict[str, object] | None:
    """Match PR27 wire bounds without truncating or extending a command."""
    if observation is None:
        return None
    limit = 600 if observation.mode is ControlMode.MANUAL_TIMED else 1_800
    remaining = observation.remaining_seconds
    if type(remaining) is not int or not 0 <= remaining <= limit:
        return None
    if observation.decision.command is ActuatorCommand.DRAIN and remaining != 0:
        return None
    decision = observation.decision
    return {
        "mode": observation.mode.value,
        "command": decision.command.value,
        "state": decision.state.value,
        "reason": decision.reason,
        "remaining_seconds": observation.remaining_seconds,
        "action": (
            "CLOSE_NOW"
            if decision.state is ControllerState.TIMED_SHOWER
            else "TIMED_SHOWER"
        ),
        "action_enabled": False,
    }
