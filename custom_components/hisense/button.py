from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .entity import HisenseEntity


async def async_setup_entry(hass, config_entry, async_add_entities):
    coordinators = hass.data[DOMAIN][config_entry.entry_id]
    entities = [HisenseRefreshButton(coordinator) for coordinator in coordinators.values()]
    async_add_entities(entities)


class HisenseRefreshButton(HisenseEntity, ButtonEntity):
    _attr_translation_key = "force_update"

    # A failed read must never prevent a manual retry.
    _attr_available_offline = True

    def __init__(self, coordinator):
        super().__init__(coordinator, "force_update_button", "force_update")
        self._attr_icon = "mdi:refresh"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self):
        await self.coordinator.async_refresh()
        if not self.coordinator.last_update_success:
            raise HomeAssistantError("Failed to refresh Hisense device status")
