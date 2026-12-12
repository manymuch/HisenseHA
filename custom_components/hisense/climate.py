import asyncio

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import (
    FAN_AUTO,
    FAN_DIFFUSE,
    FAN_HIGH,
    FAN_LOW,
    FAN_MEDIUM,
    SWING_OFF,
    SWING_ON,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, climate_limits_signal
from .entity import HisenseEntity, add_when_reported
from .profiles import AC, HEAT_PUMP


async def async_setup_entry(hass, config_entry, async_add_entities):
    coordinators = hass.data[DOMAIN][config_entry.entry_id]
    if config_entry.data.get("region") == "EU":
        from .eu_entities import EuropeanClimate

        async_add_entities([EuropeanClimate(c) for c in coordinators.values()])
        return
    entities = []
    for coordinator in coordinators.values():
        if coordinator.device_type == AC:
            entities.append(HisenseACClimate(coordinator))
        elif coordinator.device_type == HEAT_PUMP and coordinator.experimental:
            add_when_reported(
                coordinator,
                config_entry,
                async_add_entities,
                {"climate_supported": lambda c=coordinator: HisenseACClimate(c)},
            )
    async_add_entities(entities)


class HisenseACClimate(HisenseEntity, ClimateEntity):
    _attr_translation_key = "thermostat"

    def __init__(self, coordinator):
        super().__init__(coordinator, "climate", "climate")
        self._enable_turn_on_off_backwards_compatibility = False
        self._attr_hvac_modes = (
            [HVACMode.HEAT, HVACMode.COOL, HVACMode.OFF]
            if coordinator.device_type == HEAT_PUMP
            else [
                HVACMode.COOL,
                HVACMode.HEAT,
                HVACMode.DRY,
                HVACMode.FAN_ONLY,
                HVACMode.AUTO,
                HVACMode.OFF,
            ]
        )

    _attr_target_temperature_step = 1
    _HVAC = {
        0: HVACMode.FAN_ONLY,
        1: HVACMode.HEAT,
        2: HVACMode.COOL,
        3: HVACMode.DRY,
        4: HVACMode.AUTO,
    }
    _HVAC_IDS = {mode: key for key, mode in _HVAC.items()}
    _FANS = {1: FAN_DIFFUSE, 2: FAN_LOW, 3: FAN_MEDIUM, 4: FAN_HIGH}
    _FAN_IDS = {mode: key for key, mode in _FANS.items()}

    @property
    def supported_features(self):
        features = (
            ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
            | ClimateEntityFeature.TARGET_TEMPERATURE
        )
        if self.coordinator.device_type == AC:
            if (
                self.status.get("fan_mode_id") is not None
                or self.status.get("auto_wind") is not None
            ):
                features |= ClimateEntityFeature.FAN_MODE
            if self.status.get("left_right_wind_full_control") is not None:
                features |= ClimateEntityFeature.SWING_MODE
        return features

    @property
    def fan_modes(self):
        if self.supported_features & ClimateEntityFeature.FAN_MODE:
            return [FAN_AUTO, *self._FANS.values()]
        return None

    @property
    def swing_modes(self):
        if self.supported_features & ClimateEntityFeature.SWING_MODE:
            return [SWING_OFF, SWING_ON]
        return None

    @property
    def min_temp(self):
        return float(self.client.climate_min_temp)

    @property
    def max_temp(self):
        return float(self.client.climate_max_temp)

    @property
    def native_current_temperature(self):
        return self.status.get("indoor_temperature")

    @property
    def native_target_temperature(self):
        return self.status.get("desired_temperature")

    if hasattr(ClimateEntity, "native_temperature_unit"):
        _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    else:
        _attr_temperature_unit = UnitOfTemperature.CELSIUS
        current_temperature = native_current_temperature
        target_temperature = native_target_temperature

    @property
    def hvac_mode(self):
        power_on = self.status.get("power_on")
        if power_on is None:
            return None
        if not power_on:
            return HVACMode.OFF
        return self._HVAC.get(self.status.get("hvac_mode_id"))

    @property
    def fan_mode(self):
        if self.status.get("auto_wind"):
            return FAN_AUTO
        return self._FANS.get(self.status.get("fan_mode_id"))

    @property
    def swing_mode(self):
        enabled = self.status.get("left_right_wind_full_control")
        if enabled is None:
            return None
        return SWING_ON if enabled else SWING_OFF

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                climate_limits_signal(self.client.device_id),
                self._handle_climate_limits_updated,
            )
        )

    @callback
    def _handle_climate_limits_updated(self, *_args):
        self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs):
        """Set new target temperature."""
        if not self.status.get("power_on"):
            raise HomeAssistantError("Cannot set temperature when power is off")
        if self.hvac_mode == HVACMode.FAN_ONLY:
            raise HomeAssistantError("Cannot set temperature in 'Fan Only' mode")

        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is not None:
            if not self.min_temp <= temperature <= self.max_temp:
                raise HomeAssistantError("Temperature is outside the configured range")
            if await self.client.set_temperature(int(temperature)):
                self.coordinator.async_update_from_client()
                return
            raise HomeAssistantError("Failed to set Hisense AC temperature")

    async def async_set_fan_mode(self, fan_mode):
        """Set new target fan mode."""
        if not self.status.get("power_on"):
            raise HomeAssistantError("Cannot set fan mode when power is off")
        if fan_mode not in (self.fan_modes or ()):
            raise HomeAssistantError("Unsupported Hisense fan mode")
        if fan_mode == FAN_AUTO:
            if await self.client.set_auto_wind(True):
                self.coordinator.async_update_from_client()
                return
            raise HomeAssistantError("Failed to set Hisense AC automatic wind")
        fan_id = self._FAN_IDS[fan_mode]
        if await self.client.set_fan_mode(fan_id):
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError("Failed to set Hisense AC fan mode")

    async def async_set_swing_mode(self, swing_mode):
        if swing_mode not in (self.swing_modes or ()):
            raise HomeAssistantError(f"Unsupported Hisense AC swing mode: {swing_mode}")
        if not self.status.get("power_on"):
            raise HomeAssistantError("Cannot set swing mode when power is off")
        if await self.client.set_swing_mode(swing_mode == SWING_ON):
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError("Failed to set Hisense AC swing mode")

    async def async_set_hvac_mode(self, hvac_mode):
        """Set new target HVAC mode."""
        if hvac_mode == HVACMode.OFF:
            await self.async_turn_off()
            return

        if hvac_mode not in self.hvac_modes:
            raise HomeAssistantError("Unsupported climate mode")
        hvac_id = self._HVAC_IDS[hvac_mode]
        if not self.status.get("power_on"):
            same_hvac = self.status.get("hvac_mode_id") == hvac_id
            await self.async_turn_on()
            if same_hvac:
                return
            await asyncio.sleep(4)
        success = await self.client.set_hvac_mode(hvac_id)
        if success:
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError("Failed to set Hisense AC HVAC mode")

    async def async_turn_on(self):
        if await self.client.turn_on():
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError("Failed to turn on Hisense AC")

    async def async_turn_off(self):
        if await self.client.turn_off():
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError("Failed to turn off Hisense AC")
