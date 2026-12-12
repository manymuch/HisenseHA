from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .entity import HisenseEntity, add_when_reported
from .fridge_const import WORK_MODE_STATUS_KEYS
from .profiles import AC, HOOD

# status key, stable entity suffix, translation key, icon, command
_AC_SWITCHES = (
    ("screen_on", "screen", "screen_panel", "mdi:clock-digital", "set_screen_switch"),
    ("aux_heat", "aux_heat", "auxiliary_heat", "mdi:heating-coil", "set_heat_switch"),
    ("fast_cool_heat", "fast_cool_heat", "fast_cool_heat", "mdi:fan-plus", "set_fast_cool_heat"),
    ("nature_wind", "nature_wind", "nature_wind", "mdi:weather-windy", "set_nature_wind"),
    ("prompt_sound", "prompt_sound", "prompt_sound", "mdi:volume-high", "set_prompt_sound"),
)
_EXPERIMENTAL_SWITCHES = {
    AC: (
        ("fresh_air", "fresh_air", "fresh_air", "mdi:air-filter", "set_fresh_air"),
        (
            "fresh_air_auto",
            "fresh_air_auto",
            "fresh_air_auto",
            "mdi:fan-auto",
            "set_fresh_air_auto",
        ),
        ("up_down_wind", "up_down_wind", "up_down_wind", "mdi:arrow-up-down", "set_up_down_wind"),
    ),
    HOOD: (
        ("power_on", "hood_power", "hood_power", "mdi:power", "set_power"),
        ("hood_light", "hood_light", "hood_light", "mdi:lightbulb", "set_light"),
    ),
}


async def async_setup_entry(hass, config_entry, async_add_entities):
    coordinators = hass.data[DOMAIN][config_entry.entry_id]
    if config_entry.data.get("region") == "EU":
        from .eu_entities import EuropeanScreen

        async_add_entities([EuropeanScreen(c) for c in coordinators.values()])
        return
    for coordinator in coordinators.values():
        switches = _AC_SWITCHES if coordinator.device_type == AC else ()
        if coordinator.experimental:
            switches += _EXPERIMENTAL_SWITCHES.get(coordinator.device_type, ())
        add_when_reported(
            coordinator,
            config_entry,
            async_add_entities,
            {
                spec[0]: lambda c=coordinator, item=spec: HisenseSwitch(c, *item)
                for spec in switches
            },
        )

        if coordinator.device_type == "冰箱":
            factories = {
                WORK_MODE_STATUS_KEYS[mode]: lambda c=coordinator, m=mode, k=key: (
                    HisenseFridgeModeSwitch(c, m, k)
                )
                for mode, key in (
                    ("AI_ECO", "fridge_ai_eco"),
                    ("AI_CONTROL_TEMP", "fridge_ai_control_temp"),
                    ("QUIET", "fridge_quiet_mode"),
                )
            }
            factories["degerming_active"] = lambda c=coordinator: HisenseFridgeDegermingSwitch(c)
            add_when_reported(coordinator, config_entry, async_add_entities, factories)


class HisenseFridgeDegermingSwitch(HisenseEntity, SwitchEntity):
    """DBD degerming + odor removal cycle.

    One command (``DBDDegerming``) drives both: starting it turns on the ion
    degerming unit and the odor-removal path together, so the entity is named
    "degerming + odor removal" rather than just "degerming".

    ``dBDDegerming`` reports whether a cycle is currently running, so the switch
    flips itself back to off when the cycle finishes — that is the real state, not
    a UI artefact. Read-only monitoring is available separately as
    ``binary_sensor.fridge_degerming_active``, because a cycle may also be
    started by the appliance itself (schedule), not only from here.
    """

    _attr_translation_key = "fridge_degerming"
    _attr_icon = "mdi:shield-sun"

    def __init__(self, coordinator):
        super().__init__(coordinator, "fridge_degerming", "fridge_degerming")

    @property
    def is_on(self):
        return self.status.get("degerming_active")

    @property
    def extra_state_attributes(self):
        bits = self.status.get("degerming_bits") or {}
        return {f"raw_{key}": value for key, value in bits.items()}

    async def async_turn_on(self):
        if await self.client.set_fridge_degerming(True):
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError("Failed to start Hisense fridge degerming")

    async def async_turn_off(self):
        if await self.client.set_fridge_degerming(False):
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError("Failed to stop Hisense fridge degerming")


class HisenseFridgeModeSwitch(HisenseEntity, SwitchEntity):
    """冰箱独立开关：AI节能 / AI恒温 / 智能降噪。

    这些是独立功能位，可以与工作模式（日常/速冷/急冻/假日）并存，
    因此做成 switch 而不是 select 选项。
    """

    def __init__(self, coordinator, mode: str, key: str):
        super().__init__(coordinator, key, key)
        self._mode = mode
        self._status_key = WORK_MODE_STATUS_KEYS[mode]
        self._attr_translation_key = key
        self._attr_icon = {
            "AI_ECO": "mdi:leaf",
            "AI_CONTROL_TEMP": "mdi:thermometer-auto",
            "QUIET": "mdi:volume-off",
        }.get(mode, "mdi:toggle-switch")

    @property
    def available(self):
        return super().available and self.status.get(self._status_key) is not None

    @property
    def is_on(self):
        return self.status.get(self._status_key)

    async def async_turn_on(self):
        if await self.client.set_fridge_mode(self._mode, enable=True):
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError(f"Failed to turn on Hisense fridge {self._mode}")

    async def async_turn_off(self):
        if await self.client.set_fridge_mode(self._mode, enable=False):
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError(f"Failed to turn off Hisense fridge {self._mode}")


class HisenseSwitch(HisenseEntity, SwitchEntity):
    """An on/off control backed by a reported device property."""

    def __init__(self, coordinator, key, suffix, translation, icon, command):
        super().__init__(coordinator, suffix, suffix, icon)
        self._attr_translation_key = translation
        self._key = key
        self._command = getattr(self.client, command)

    @property
    def is_on(self):
        return self.status.get(self._key)

    @property
    def available(self):
        return super().available and self.is_on is not None

    async def _set(self, enabled):
        if not await self._command(enabled):
            raise HomeAssistantError(f"Hisense could not set {self._key}")
        self.coordinator.async_update_from_client()

    async def async_turn_on(self, **kwargs):
        await self._set(True)

    async def async_turn_off(self, **kwargs):
        await self._set(False)
