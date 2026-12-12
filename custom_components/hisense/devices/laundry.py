"""Read-only AIHome laundry devices."""

import hashlib
import json
import logging

from ..aihome import _as_flag, _as_int, _HiSenseDevice

_LOGGER = logging.getLogger(__name__)

WASHER_PHASE_LABELS = {
    0: "standby",
    1: "reservation_wait",
    2: "soaking",
    3: "prewash",
    4: "main_wash",
    5: "rinse",
    6: "spin",
    7: "complete",
    8: "drying",
    9: "air_dry",
    10: "fresh_care",
}
_WASHER_MIN_STATUS_VALUES = 101
_WASHER_TEMPERATURE_LABELS = {
    0: "ambient",
    2: "temperature_20_c",
    3: "temperature_30_c",
    4: "temperature_40_c",
    6: "temperature_60_c",
    9: "temperature_95_c",
}
_WASHER_DRY_SETTING_LABELS = {
    0: "off",
    1: "ready_to_wear",
    2: "ironing",
    3: "storage",
    4: "timed_dry_level_1",
    5: "timed_dry_level_2",
    6: "timed_dry_level_3",
    7: "timed_dry_level_4",
    8: "timed_dry_level_5",
    9: "timed_dry_level_6",
}
# The named-states format reports the actual wash temperature in degrees
# Celsius instead of the numbered index used by the legacy array format.
_WASHER_STATES_TEMPERATURE_VALUES = (20, 30, 40, 60, 95)


# Named states and older positional payloads use different numeric phase codes.
_NAMED_PHASES = {
    0: "standby",
    1: "reservation_wait",
    2: "main_wash",
    3: "rinse",
    4: "spin",
    5: "drying",
    7: "complete",
    10: "air_dry",
    11: "fresh_care",
}


_DRYER_PHASES = {code: _NAMED_PHASES[code] for code in (0, 1, 5, 7, 10, 11)}


def _cycle_state(states, phases):
    powered = _as_flag(states.get("powerStatus"))
    phase = _as_int(states.get("runStatus"))
    pause = _as_int(states.get("startPauseStatus"))
    if powered is None:
        state = None
    elif not powered:
        state = "off"
    elif phase == 7:
        state = "complete"
    elif pause == 1 or states.get("startPauseStatus") in ("true", "on"):
        state = "paused"
    elif pause == 2 or _as_int(states.get("startStop")) == 1 or phase in (2, 3, 4, 5, 6, 10, 11):
        state = "running"
    elif phase == 1 and pause is None and "startStop" not in states:
        # Older devices report a simple 0/1 running flag without a phase.
        state = "running"
    elif phase in (0, 1) or pause == 0:
        state = "standby"
    else:
        state = None
    return {
        "machine_state": state,
        "run_state": phase,
        "phase": phase,
        "phase_label": phases.get(phase)
        if powered and not (state == "running" and phase == 1)
        else None,
        "power_on": powered,
    }


class _LaundryDevice(_HiSenseDevice):
    """Common read-only behavior for both laundry protocols."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.status = {
            "protocol_payload_length": 0,
            "protocol_payload_sha256": "",
            "protocol_raw_values": [],
            "protocol_changed_indices": [],
            "protocol_nonzero_values": {},
        }

    def _store_states(self, updates: dict, states: dict) -> None:
        """Store parsed state updates and refresh the protocol debug fields."""
        canonical = ",".join(f"{key}={states[key]}" for key in sorted(states))
        self.status.update(updates)
        self.status.update(
            {
                "protocol_payload_length": len(states),
                "protocol_payload_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
                "protocol_raw_values": [],
                "protocol_changed_indices": [],
                "protocol_nonzero_values": {
                    key: value
                    for key, value in states.items()
                    if str(value).isdecimal() and len(str(value)) < 7 and int(value) != 0
                },
            }
        )

    def _parse_detail(self, result):
        states = self._detail_states(result)
        if states and result["payload"].get("status") in (None, "SUCCESS"):
            self._update_from_states(states)
            return self.get_status()
        return None

    async def _send_aihome_action(self, command, params, *, source_name=None):
        """Keep laundry support read-only even if an inherited method is called."""
        return False

    async def _send_aihome_label(self, label_key: str, label_value) -> bool:
        """Keep laundry support read-only even if an inherited method is called."""
        return False

    def get_status(self):
        return json.loads(json.dumps(self.status))


class HiSenseWasher(_LaundryDevice):
    """Washers with named states or a legacy positional payload."""

    @classmethod
    def _status_success(cls, result) -> bool:
        if cls._success(result):
            return True
        if not isinstance(result, dict):
            return False
        if result.get("httpCode") in (401, 403):
            return False
        payload = result.get("payload")
        if isinstance(payload, dict) and "status" in payload:
            return False
        response = result.get("response")
        return isinstance(response, dict) and isinstance(response.get("deviceStatusList"), list)

    @classmethod
    def _extract_status_values(cls, result) -> list[int]:
        if not isinstance(result, dict):
            raise ValueError("missing response object")

        payload = result.get("payload") or {}
        raw_status = payload.get("deviceStatus") if isinstance(payload, dict) else None
        if raw_status is None:
            response = result.get("response") or {}
            status_list = response.get("deviceStatusList") if isinstance(response, dict) else None
            if isinstance(status_list, list) and status_list:
                first_status = status_list[0]
                if isinstance(first_status, dict):
                    raw_status = first_status.get("deviceStatus")

        if isinstance(raw_status, str):
            values = [int(value.strip()) for value in raw_status.split(",")]
        elif isinstance(raw_status, list):
            values = [int(value) for value in raw_status]
        else:
            raise ValueError("missing deviceStatus")

        if len(values) < _WASHER_MIN_STATUS_VALUES:
            raise ValueError(
                f"washer status has {len(values)} values; expected at least "
                f"{_WASHER_MIN_STATUS_VALUES}"
            )
        return values

    def _update_status_from_result(self, result) -> bool:
        try:
            values = self._extract_status_values(result)
        except (TypeError, ValueError):
            _LOGGER.error("Failed to parse Hisense washer status", exc_info=True)
            return False

        previous = self.status.get("protocol_raw_values", [])
        changed = (
            [
                index
                for index in range(max(len(previous), len(values)))
                if (previous[index] if index < len(previous) else None)
                != (values[index] if index < len(values) else None)
            ]
            if previous
            else []
        )
        canonical = ",".join(str(value) for value in values)
        phase = values[11]
        power_on = values[9] == 1
        run_state = values[8]
        if not power_on:
            machine_state = "off"
        elif phase == 7:
            machine_state = "complete"
        elif run_state == 1:
            machine_state = "running"
        elif run_state == 0 and phase == 0:
            machine_state = "standby"
        elif run_state == 0:
            machine_state = "paused"
        else:
            machine_state = f"unknown_{run_state}"

        self.status = {
            "machine_state": machine_state,
            "run_state": run_state,
            "power_on": power_on,
            "phase": phase,
            "phase_label": WASHER_PHASE_LABELS.get(phase, f"unknown_{phase}"),
            "program": values[12],
            "remaining_minutes": values[28] * 256 + values[29],
            "gate_locked": values[6] == 1,
            "fault": values[27],
            "motor_speed": values[13] * 256 + values[14],
            "temperature_raw": values[15],
            "configured_spin": values[37] * 100,
            "configured_temperature": _WASHER_TEMPERATURE_LABELS.get(
                values[38], f"unknown_{values[38]}"
            ),
            "child_lock": values[100] == 1,
            "dry_setting": _WASHER_DRY_SETTING_LABELS.get(values[80], f"unknown_{values[80]}"),
            "protocol_payload_length": len(values),
            "protocol_payload_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
            "protocol_raw_values": values,
            "protocol_changed_indices": changed,
            "protocol_nonzero_values": {
                str(index): value for index, value in enumerate(values) if value != 0
            },
        }
        _LOGGER.debug(
            "Hisense washer status: length=%s sha256=%s changed_indices=%s",
            len(values),
            self.status["protocol_payload_sha256"],
            changed,
        )
        return True

    def _update_from_states(self, states: dict):
        """Parse the named AIHome states map reported by newer washers."""

        temperature = _as_int(states.get("washTemperature"))
        dry_value = _as_int(states.get("dry"))
        door = states.get("doorLockStatus")
        updates = {
            "program": _as_int(states.get("workMode")),
            "remaining_minutes": _as_int(states.get("remainRunTime")),
            "fault": _as_int(states.get("fault")),
            "motor_speed": _as_int(states.get("rotarySpeed")),
            "temperature_raw": temperature,
            "configured_spin": _as_int(states.get("dehydrationSpeed")),
            "configured_temperature": (
                (
                    "ambient"
                    if temperature == 0
                    else f"temperature_{temperature}_c"
                    if temperature in _WASHER_STATES_TEMPERATURE_VALUES
                    else f"unknown_{temperature}"
                )
                if temperature is not None
                else None
            ),
            "dry_setting": (
                _WASHER_DRY_SETTING_LABELS.get(dry_value, f"unknown_{dry_value}")
                if dry_value is not None
                else None
            ),
            "gate_locked": None if door in (None, "--") else str(door) == "1",
            "child_lock": _as_flag(states.get("childLock")),
        }
        updates.update(_cycle_state(states, _NAMED_PHASES))
        self._store_states(updates, states)
        return set(updates)

    def _parse_detail(self, result):
        if status := super()._parse_detail(result):
            return status
        if not self._status_success(result) or not self._update_status_from_result(result):
            return None
        return self.get_status()


class HiSenseDryer(_LaundryDevice):
    """Read-only AIHome client for Hisense dryers."""

    def _update_from_states(self, states: dict):
        """Parse the named AIHome states map reported by Hisense dryers."""

        method = states.get("dryingMethod")
        door = states.get("doorLockStatus")
        updates = {
            "program": _as_int(states.get("workMode")),
            "remaining_minutes": _as_int(states.get("remainRunTime")),
            "dry_level": _as_int(states.get("dryLevel")),
            "dry_temperature": _as_int(states.get("dryTemperature")),
            "drying_method": None if method in (None, "--") else str(method),
            "fault": _as_int(states.get("fault")),
            "gate_locked": None if door in (None, "--") else str(door) == "1",
            "child_lock": _as_flag(states.get("childLock")),
        }
        updates.update(_cycle_state(states, _DRYER_PHASES))
        self._store_states(updates, states)
        return set(updates)
