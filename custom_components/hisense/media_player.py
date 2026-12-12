"""AIHome TV state and supported media actions."""

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .entity import HisenseEntity
from .profiles import TV


async def async_setup_entry(hass, config_entry, async_add_entities):
    async_add_entities(
        HisenseTelevision(c)
        for c in hass.data[DOMAIN][config_entry.entry_id].values()
        if c.device_type == TV
    )


class HisenseTelevision(HisenseEntity, MediaPlayerEntity):
    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.TV

    def __init__(self, coordinator):
        super().__init__(coordinator, "tv", "tv")

    @property
    def supported_features(self):
        features = MediaPlayerEntityFeature(0)
        if self.coordinator.tv_power_off_only or self.coordinator.remote_enabled:
            features |= MediaPlayerEntityFeature.TURN_OFF
        if self.coordinator.remote_enabled:
            features |= MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.VOLUME_STEP
            if self.is_volume_muted is not None:
                features |= MediaPlayerEntityFeature.VOLUME_MUTE
        return features

    @property
    def state(self):
        if self.status.get("online") is False or self.status.get("power_on") is False:
            return MediaPlayerState.OFF
        if self.status.get("power_on") is True:
            return MediaPlayerState.ON
        return None

    @property
    def source(self):
        return self.status.get("source")

    @property
    def volume_level(self):
        volume = self.status.get("volume")
        return volume / 100 if volume is not None else None

    @property
    def is_volume_muted(self):
        return self.status.get("is_volume_muted")

    async def async_turn_off(self):
        if not self.supported_features & MediaPlayerEntityFeature.TURN_OFF:
            raise HomeAssistantError("TV controls are disabled")
        if not await self.client.set_power(False):
            raise HomeAssistantError("TV power-off failed")
        self.coordinator.async_update_from_client()

    async def async_turn_on(self):
        if not self.coordinator.remote_enabled or not await self.client.set_power(True):
            raise HomeAssistantError("TV power-on failed")
        self.coordinator.async_update_from_client()

    async def _key(self, key):
        if not self.coordinator.remote_enabled or not await self.client.send_key(key):
            raise HomeAssistantError("TV key command failed")
        self.coordinator.async_update_from_client()

    async def async_volume_up(self):
        await self._key("KEY_VOLUMEUP")

    async def async_volume_down(self):
        await self._key("KEY_VOLUMEDOWN")

    async def async_mute_volume(self, mute):
        if self.is_volume_muted is None:
            raise HomeAssistantError("TV mute state is unknown")
        if self.is_volume_muted != mute:
            await self._key("KEY_MUTE")
