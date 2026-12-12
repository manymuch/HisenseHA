"""AIHome AC, heat pump and room temperature controller."""

import logging
import math

from ..aihome import _as_flag, _as_int, _as_number, _HiSenseDevice

_LOGGER = logging.getLogger(__name__)


class HiSenseAC(_HiSenseDevice):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.climate_min_temp = 16
        self.climate_max_temp = 32
        self.custom_limits = False
        self.reported_limits = None
        self._vertical_field = None

    _HVAC_MODES = {0: "FAN_ONLY", 1: "HEAT", 2: "COOL", 3: "DRY", 4: "AUTO"}
    _FAN_MODES = {1: "DIFFUSE", 2: "LOW", 3: "MEDIUM", 4: "HIGH"}

    def _update_from_states(self, states: dict):
        status = {}
        # Some models report a louver angle alongside a separate swing switch.
        if states.get("upDownWindFullControl") not in (None, "", "--"):
            self._vertical_field = "upDownWindFullControl"
        elif "upDownWind" in states and self._vertical_field is None:
            self._vertical_field = "upDownWind"

        for field, key, convert in (
            ("onlineStatus", "onlineStatus", str),
            ("powerStatus", "power_on", _as_flag),
            ("modes", "hvac_mode_id", _as_int),
            ("workMode", "hvac_mode_id", _as_int),
            ("mode", "hvac_mode_id", _as_int),
            ("setTemperature", "desired_temperature", _as_number),
            ("desiredTemperature", "desired_temperature", _as_number),
            ("realTemperature", "indoor_temperature", _as_number),
            ("indoorTemperature", "indoor_temperature", _as_number),
            ("windSpeed", "fan_mode_id", _as_int),
            ("screenSwitch", "screen_on", _as_flag),
            ("heatSwitch", "aux_heat", _as_flag),
            ("natrueWind", "nature_wind", _as_flag),
            ("natureWind", "nature_wind", _as_flag),
            ("autoWind", "auto_wind", _as_flag),
            ("leftRightWind", "left_right_wind", _as_int),
            ("leftRightWindFullControl", "left_right_wind_full_control", _as_flag),
            ("fastCoolHeatSwitch", "fast_cool_heat", _as_flag),
            (self._vertical_field, "up_down_wind", _as_flag),
            ("ventilationWindSwitch", "fresh_air", _as_flag),
            ("autoVentilationWind", "fresh_air_auto", _as_flag),
            ("ventilationWindSpeed", "fresh_air_speed", _as_int),
            ("ventilationModes", "fresh_air_mode", _as_int),
            ("realTimePower", "real_time_power", _as_number),
            ("compressorFrequency", "compressor_frequency", _as_number),
            ("humidity", "indoor_humidity", _as_number),
        ):
            if field not in states or key in status:
                continue
            raw = states[field]
            value = None if raw in (None, "--", "") else convert(raw)
            if value is None:
                self.status.pop(key, None)
            else:
                status[key] = value

        if "hvac_mode_id" in status:
            status["hvac_mode"] = self._HVAC_MODES.get(status["hvac_mode_id"])
        if "fan_mode_id" in status:
            status["fan_mode"] = self._FAN_MODES.get(status["fan_mode_id"])
        self.status.update(status)
        return set(status)

    async def turn_on(self):
        return await self._set_power(True)

    async def turn_off(self):
        return await self._set_power(False)

    async def set_temperature(self, temperature):
        if self.reported_limits:
            low, high = self.reported_limits
            if not low <= temperature <= high:
                return False
        if not self.climate_min_temp <= temperature <= self.climate_max_temp:
            return False
        return await self._set_action(
            "connector.device.command.SetTemperature",
            {"setTemperature": {"value": temperature}},
            {"desired_temperature": temperature},
        )

    async def set_fan_mode(self, fan_mode_id):
        return await self._set_action(
            "connector.device.command.SetWindSpeed",
            {"windSpeed": fan_mode_id},
            {
                "fan_mode_id": fan_mode_id,
                "fan_mode": self._FAN_MODES[fan_mode_id],
                "auto_wind": False,
            },
        )

    async def set_hvac_mode(self, mode_id):
        return await self._set_action(
            "connector.device.command.SetModes",
            {"modes": {"value": mode_id}},
            {"hvac_mode_id": mode_id, "hvac_mode": self._HVAC_MODES[mode_id]},
        )

    async def _set_switch(self, field, key, enabled, *, command=None):
        command = command or f"Set{field[0].upper()}{field[1:]}"
        return await self._set_action(
            f"connector.device.command.{command}",
            {field: {"value": int(enabled)}},
            {key: enabled},
        )

    async def set_screen_switch(self, enabled: bool):
        return await self._set_switch("screenSwitch", "screen_on", enabled)

    async def set_heat_switch(self, enabled: bool):
        return await self._set_switch("heatSwitch", "aux_heat", enabled)

    async def set_swing_mode(self, enabled: bool):
        return await self._set_switch(
            "leftRightWindFullControl", "left_right_wind_full_control", enabled
        )

    async def set_fast_cool_heat(self, enabled: bool):
        return await self._set_switch("fastCoolHeatSwitch", "fast_cool_heat", enabled)

    async def set_nature_wind(self, enabled: bool):
        return await self._set_switch("natrueWind", "nature_wind", enabled)

    async def set_auto_wind(self, enabled: bool):
        return await self._set_switch("autoWind", "auto_wind", enabled, command="SetWindSpeed")

    async def set_up_down_wind(self, enabled):
        if not self._vertical_field or self.status.get("up_down_wind") is None:
            return False
        return await self._set_switch(self._vertical_field, "up_down_wind", enabled)

    async def set_fresh_air(self, enabled):
        return await self._set_switch("ventilationWindSwitch", "fresh_air", enabled)

    async def set_fresh_air_auto(self, enabled):
        return await self._set_switch("autoVentilationWind", "fresh_air_auto", enabled)

    async def set_fresh_air_speed(self, speed):
        if speed not in range(4):
            return False
        return await self._set_action(
            "connector.device.command.SetVentilationWindSpeed",
            {"ventilationWindSpeed": speed},
            {"fresh_air_speed": speed},
        )

    async def set_prompt_sound(self, enabled: bool):
        if not await self._send_aihome_label(
            self.BUZZER_SOUND_LABEL,
            int(enabled),
        ):
            return False
        self._set_pending_status({"prompt_sound": bool(enabled)})
        return True

    async def get_energy(self):
        return await self.refresh_energy()

    @staticmethod
    def _energy_data(body: dict) -> dict:
        """Unwrap both the native bridge and direct server response shapes."""
        node = body
        energy_keys = {
            "todayEnergy",
            "runTime",
        }
        for _ in range(4):
            if not isinstance(node, dict):
                return {}
            if energy_keys.intersection(node):
                return node
            next_node = node.get("data")
            if not isinstance(next_node, dict):
                next_node = node.get("payload")
            if not isinstance(next_node, dict):
                return {}
            node = next_node
        return {}

    async def refresh_energy(self):
        """Read today's AC energy and accumulated runtime."""
        if not await self.refresh() or not self.home_id:
            return None

        parameters = {
            "accessToken": self.access_token,
            "deviceId": str(self.cloud_device_id),
            "homeId": self.home_id,
            "partnerId": str(self.partner_id),
            "wifiId": str(self.wifi_id),
        }
        today_body = await self._post_parameters(self.session, self.ENERGY_TODAY_PATH, parameters)

        today_data = self._energy_data(today_body)
        values = {
            "today_energy": _as_number(today_data.get("todayEnergy")),
            "run_time": _as_number(today_data.get("runTime")),
        }
        if not any(value is not None for value in values.values()):
            _LOGGER.debug("Hisense AIHome energy response did not contain data")
            return None

        self.status.update({key: value for key, value in values.items() if value is not None})
        return self.get_status()


class HiSenseRoomController(_HiSenseDevice):
    """Read ambient temperature from the central-system room controller."""

    def _update_from_states(self, states: dict) -> set[str]:
        updated = super()._update_from_states(states)
        temperature = None
        for key in (
            "realTemperature",
            "indoorTemperature",
            "roomTemperature",
            "currentTemperature",
        ):
            raw_value = states.get(key)
            if isinstance(raw_value, bool):
                continue
            value = _as_number(raw_value)
            if value is not None and math.isfinite(value):
                temperature = value
                break

        self.status["indoor_temperature"] = temperature
        return updated | {"indoor_temperature"}


class HiSenseHeatPump(HiSenseAC):
    """HSXC-FD01 controllers that expose the AIHome climate state map."""

    def _update_from_states(self, states):
        updated = super()._update_from_states(states)
        low = _as_int(states.get("minSetTemperature"))
        high = _as_int(states.get("maxSetTemperature"))
        if low is not None and high is not None and 0 <= low < high <= 100:
            self.reported_limits = (low, high)
            if not self.custom_limits:
                self.climate_min_temp, self.climate_max_temp = low, high
        climate_fields = {"power_on", "desired_temperature", "hvac_mode_id"}
        if climate_fields <= updated and self.status["hvac_mode_id"] in (1, 2):
            self.status["climate_supported"] = True
        for field, key in (
            ("realWaterTemperature", "water_temperature"),
            ("setWaterTemperature", "water_target"),
            ("outdoorTemperature", "outdoor_temperature"),
        ):
            if field in states:
                self.status[key] = _as_number(states[field])
                updated.add(key)
        return updated
