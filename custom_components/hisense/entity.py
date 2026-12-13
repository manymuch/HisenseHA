"""Shared entity helpers for the Hisense integration."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN, ROOM_CONTROLLER_MODEL, ROOM_CONTROLLER_TYPE
from .profiles import HEAT_PUMP, HOOD, TV, UNKNOWN


def add_when_reported(coordinator, entry, async_add_entities, factories):
    """Create optional entities once, even if the first good read comes after setup."""
    pending = dict(factories)

    def unsubscribe():
        nonlocal remove
        if remove:
            remove()
            remove = None

    def add_supported():
        state = coordinator.data or {}
        entities = []
        for key in list(pending):
            if state.get(key) is not None:
                entities.append(pending.pop(key)())
        if entities:
            async_add_entities(entities)
        if not pending:
            unsubscribe()

    remove = None
    add_supported()
    if pending:
        remove = coordinator.async_add_listener(add_supported)
        entry.async_on_unload(unsubscribe)


class HisenseEntity(CoordinatorEntity):
    """Base entity with refrigerator-specific offline handling.

    Refrigerators retain cached values after cloud read failures and become
    unavailable when explicitly offline. Their connectivity, refresh, and
    timestamp entities can opt out. Other devices use coordinator availability.
    """

    _attr_has_entity_name = True

    #: Keep the entity available when the device or the cloud is unreachable.
    _attr_available_offline: bool = False

    def __init__(
        self,
        coordinator,
        unique_suffix: str,
        object_suffix: str,
        icon: str | None = None,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)

        device_id = coordinator.client.device_id
        slugified_device_id = slugify(device_id)

        self._attr_unique_id = f"{unique_suffix}_{slugified_device_id}"
        self._attr_suggested_object_id = f"{object_suffix}_{slugified_device_id}"

        if icon:
            self._attr_icon = icon

    @property
    def client(self):
        """Return the device API client."""
        return self.coordinator.client

    @property
    def available(self) -> bool:
        """Use the refrigerator online flag or standard coordinator availability."""
        if self._attr_available_offline:
            return True
        if self.coordinator.device_type != "冰箱":
            return super().available
        return self.status.get("online") is not False

    @property
    def status(self) -> dict[str, Any]:
        """Return the latest coordinated status."""
        return self.coordinator.data or self.client.get_status()

    @property
    def device_info(self):
        """Return Home Assistant device registry info."""
        device_type = self.coordinator.device_type
        device_name = getattr(self.client, "device_name", "")

        if device_type == ROOM_CONTROLLER_TYPE:
            translation_key = None
            name = device_name or ROOM_CONTROLLER_TYPE
        elif device_type in (TV, HOOD, HEAT_PUMP, UNKNOWN):
            translation_key = None
            name = device_name or device_type
        elif device_type == "冰箱":
            translation_key = "hisense_fridge"
            name = device_name if device_name else "Hisense Fridge"
        elif device_type == "洗衣机":
            translation_key = "hisense_washer"
            name = device_name if device_name else "Hisense Washer"
        elif device_type == "干衣机":
            translation_key = "hisense_dryer"
            name = device_name if device_name else "Hisense Dryer"
        elif device_type == "热水器":
            translation_key = "hisense_water_heater"
            name = device_name if device_name else "Hisense Water Heater"
        else:
            translation_key = "hisense_ac"
            name = device_name if device_name else "Hisense AC"

        return {
            "identifiers": {(DOMAIN, self.client.device_id)},
            "name": name,
            "translation_key": translation_key,
            "manufacturer": "Hisense",
            "model": ROOM_CONTROLLER_MODEL
            if device_type == ROOM_CONTROLLER_TYPE
            else getattr(self.client, "model", None) or device_name,
            "serial_number": self.client.device_id,
        }
