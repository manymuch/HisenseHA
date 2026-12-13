"""Read-only discovery fallback for AIHome devices with unknown profiles."""

from ..aihome import _as_flag, _as_number, _HiSenseDevice


# Only publish fields with known units. Keep unrecognized values out of HA.
_MEASUREMENTS = {
    "realTemperature": ("current_temperature", -60, 150),
    "indoorTemperature": ("indoor_temperature", -60, 80),
    "outdoorTemperature": ("outdoor_temperature", -80, 80),
    "setTemperature": ("desired_temperature", -60, 150),
    "realWaterTemperature": ("water_temperature", -20, 120),
    "setWaterTemperature": ("water_target", -20, 120),
    "realTimePower": ("real_time_power", 0, 100000),
    "compressorFrequency": ("compressor_frequency", 0, 500),
    "humidity": ("indoor_humidity", 0, 100),
}


class HiSenseGeneric(_HiSenseDevice):
    """Report common readings without guessing commands from the appliance name."""

    def _update_from_states(self, states):
        # A successful read with no recognized fields is still useful for diagnostics.
        self.status = {
            "protocol_payload_length": len(states),
            "online": _as_flag(states.get("onlineStatus")),
            "power_on": _as_flag(states.get("powerStatus")),
        }
        for field, (key, minimum, maximum) in _MEASUREMENTS.items():
            raw = states.get(field)
            if isinstance(raw, bool):
                continue
            value = _as_number(raw)
            if value is not None and minimum <= value <= maximum:
                self.status[key] = value
        return set(self.status)

    async def _send_aihome_action(self, command, params, *, source_name=None):
        return False

    async def _send_aihome_label(self, label_key, label_value):
        return False
