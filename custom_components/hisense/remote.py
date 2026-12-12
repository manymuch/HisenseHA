"""Optional AIHome TV navigation commands."""

import asyncio

from homeassistant.components.remote import (
    ATTR_DELAY_SECS,
    ATTR_NUM_REPEATS,
    RemoteEntity,
)
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .devices.television import REMOTE_KEYS
from .entity import HisenseEntity


async def async_setup_entry(hass, config_entry, async_add_entities):
    async_add_entities(
        HisenseRemote(c)
        for c in hass.data[DOMAIN][config_entry.entry_id].values()
        if c.remote_enabled
    )


class HisenseRemote(HisenseEntity, RemoteEntity):
    _attr_translation_key = "tv_remote"

    def __init__(self, coordinator):
        super().__init__(coordinator, "tv_remote", "tv_remote")

    @property
    def is_on(self):
        return self.status.get("power_on")

    async def _power(self, enabled):
        if not await self.client.set_power(enabled):
            raise HomeAssistantError("TV power command failed")
        self.coordinator.async_update_from_client()

    async def async_turn_on(self, **kwargs):
        await self._power(True)

    async def async_turn_off(self, **kwargs):
        await self._power(False)

    async def async_send_command(self, command, **kwargs):
        keys = [REMOTE_KEYS.get(name.lower(), name.upper()) for name in command]
        if not keys or any(key not in REMOTE_KEYS.values() for key in keys):
            raise HomeAssistantError("Unsupported TV remote command")
        sent = False
        try:
            for _ in range(kwargs.get(ATTR_NUM_REPEATS, 1)):
                for key in keys:
                    if sent:
                        await asyncio.sleep(kwargs.get(ATTR_DELAY_SECS, 0.4))
                    if not await self.client.send_key(key):
                        raise HomeAssistantError("TV remote command failed")
                    sent = True
        finally:
            if sent:
                self.coordinator.async_update_from_client()
