"""AIHome storage water heater with legacy mode and setpoint commands."""

import json
import time
import uuid

from ..aihome import _as_flag, _as_int, _as_number, _HiSenseDevice


class HiSenseWaterHeater(_HiSenseDevice):
    """AIHome storage water heater."""

    MIN_TEMPERATURE = 30
    MAX_TEMPERATURE = 75
    REMOTE_LOGIC_URL = "https://api-wg.hismarttv.com/agw/dsg/outer/uploadRemoteLogicCmd"

    def _update_from_states(self, states: dict) -> set[str]:
        fields = {
            "powerStatus": ("power_on", _as_flag),
            "realWaterTemperature": ("current_temperature", _as_number),
            "setWaterTemperature": ("target_temperature", _as_number),
            "workMode": ("work_mode", _as_int),
        }
        updates = {
            key: convert(states[field])
            for field, (key, convert) in fields.items()
            if field in states
        }
        self.status.update(updates)
        return set(updates)

    async def turn_on(self):
        return await self._set_action(
            "connector.device.command.Power",
            {"onAndOff": {"value": "1"}},
            {"power_on": True},
        )

    async def turn_off(self):
        return await self._set_action(
            "connector.device.command.Power",
            {"onAndOff": {"value": "0"}},
            {"power_on": False},
        )

    async def set_temperature(self, temperature):
        if not self.MIN_TEMPERATURE <= temperature <= self.MAX_TEMPERATURE:
            return False
        temperature = round(temperature)
        if not await self._send_remote_logic_command(5, temperature):
            return False
        self._set_pending_status({"target_temperature": temperature})
        return True

    async def set_mode(self, mode_id):
        if not await self._send_remote_logic_command(4, mode_id):
            return False
        self._set_pending_status({"work_mode": mode_id})
        return True

    async def _send_remote_logic_command(self, command_id, value):
        device_prefix, separator, device_suffix = self.cloud_device_id.rpartition(":")
        wifi_id = self.wifi_id or device_prefix
        if not wifi_id:
            return False

        async def send(token):
            return await self._post_remote_command(
                token,
                wifi_id,
                device_suffix if separator else self.cloud_device_id,
                command_id,
                value,
            )

        return await self._control_request(send)

    async def _post_remote_command(self, token, wifi_id, device_id, command_id, value):
        params = {
            "format": "1",
            "nouncestr": uuid.uuid4().hex,
            "timeStamp": int(time.time()),
            "timezone": "28800",
            "version": "8.0",
            "accessToken": token,
            "sourceType": "1",
            "appType": "0",
            "languageId": "0",
            "signVersion": "0",
        }
        payload = {
            "cmdList": [{"cmdOrder": 1, "cmdId": command_id, "cmdParm": value}],
            "wifiId": wifi_id,
            "deviceId": device_id,
            "homeId": self.home_id,
            "cmdVersion": 1,
            "extendParm": "",
            "accessToken": token,
            "customerId": self.customer_id,
        }
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "User-Agent": "okhttp/3.12.13-1.1",
            "Accept": "application/json",
        }
        async with self.session.post(
            self.REMOTE_LOGIC_URL,
            timeout=30,
            params=params,
            headers=headers,
            data=json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
        ) as response:
            if response.status in (401, 403):
                return {"httpCode": response.status}
            if response.status != 200:
                return {}
            result = await response.json()
        reply = result.get("response") if isinstance(result, dict) else None
        if isinstance(reply, dict) and str(reply.get("resultCode")) == "0":
            return {"payload": {"status": "SUCCESS"}}
        if self._auth_failure(result):
            return result
        return {}
