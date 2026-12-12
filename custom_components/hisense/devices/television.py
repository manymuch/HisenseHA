"""Hisense AIHome television controls."""

from ..aihome import _as_flag, _as_int, _HiSenseDevice

REMOTE_KEYS = {
    "up": "KEY_UP",
    "down": "KEY_DOWN",
    "left": "KEY_LEFT",
    "right": "KEY_RIGHT",
    "ok": "KEY_OK",
    "back": "KEY_RETURNS",
    "home": "KEY_HOME",
    "menu": "KEY_MENU",
    "settings": "KEY_SETTING",
    "live": "KEY_LIVE",
    "mute": "KEY_MUTE",
    "volume_up": "KEY_VOLUMEUP",
    "volume_down": "KEY_VOLUMEDOWN",
}


class HiSenseTV(_HiSenseDevice):
    """Report only values received from the device."""

    def _update_from_states(self, states):
        updates = {}
        for key, aliases in (
            ("power_on", ("powerStatus", "power")),
            ("online", ("onlineStatus",)),
            ("is_volume_muted", ("mute", "isMute")),
        ):
            for field in aliases:
                if states.get(field) not in (None, "", "--"):
                    updates[key] = _as_flag(states[field])
                    break
        volume = _as_int(states.get("volume"))
        if volume is not None and 0 <= volume <= 100:
            updates["volume"] = volume
        source = states.get("source", states.get("input"))
        if source not in (None, "", "--"):
            updates["source"] = str(source)
        self.status.update(updates)
        return set(updates)

    async def set_power(self, enabled):
        # A toggle fallback could reverse a successful but delayed command.
        return await self._set_power(enabled)

    async def send_key(self, key):
        if key not in REMOTE_KEYS.values():
            return False
        return await self._send_aihome_action(
            "connector.device.command.PressKeyEvent", {"key": key}
        )
