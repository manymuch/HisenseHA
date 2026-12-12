"""AIHome range hood state and controls."""

from ..aihome import _as_flag, _as_int, _HiSenseDevice


class HiSenseHood(_HiSenseDevice):
    def _update_from_states(self, states):
        updates = {}
        for field, key, convert in (
            ("powerStatus", "power_on", _as_flag),
            ("windSpeed", "hood_speed", _as_int),
            ("gearControl", "hood_speed", _as_int),
            ("lightSwitch", "hood_light", _as_flag),
            ("lightSwitchControl", "hood_light", _as_flag),
        ):
            if key not in updates and states.get(field) not in (None, "", "--"):
                updates[key] = convert(states[field])
        self.status.update(updates)
        return set(updates)

    async def set_power(self, enabled):
        return await self._set_power(enabled)

    async def set_light(self, enabled):
        return await self._set_action(
            "connector.device.function.LightSwitchControl",
            {"lightSwitch": {"value": int(enabled)}},
            {"hood_light": enabled},
        )

    async def set_speed(self, speed):
        if speed not in range(5):
            return False
        return await self._set_action(
            "connector.device.function.WindSpeed",
            {"windSpeed": {"value": speed}},
            {"hood_speed": speed},
        )
