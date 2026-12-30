"""Refrigerator selects with options derived from reported model capabilities."""

import asyncio
from collections.abc import Mapping

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

from .const import DOMAIN
from .entity import HisenseEntity, add_when_reported
from .fridge_const import DRAWERS, WORK_MODE_LABELS
from .profiles import AC, HOOD

#: 「自定义」= 退出正在运行的预设模式（下发 value="0"），不是只读展示值。
CUSTOM_MODE = "自定义"
#: 预设模式选项（与小程序 / App 一致）。
WORK_MODE_OPTIONS = ["智能", "速冷", CUSTOM_MODE]
WORK_MODE_DESCRIPTION = SelectEntityDescription(
    key="work_mode_select",
    translation_key="fridge_work_mode_select",
    options=WORK_MODE_OPTIONS,
    icon="mdi:tune",
)


async def async_setup_entry(hass, config_entry, async_add_entities):
    coordinators = hass.data[DOMAIN][config_entry.entry_id]
    for coordinator in coordinators.values():
        if not coordinator.experimental:
            continue
        if coordinator.device_type == AC:
            add_when_reported(
                coordinator,
                config_entry,
                async_add_entities,
                {
                    "fresh_air_speed": lambda c=coordinator: HisenseSpeedSelect(
                        c,
                        "fresh_air_speed",
                        ["auto", "low", "medium", "high"],
                        c.client.set_fresh_air_speed,
                    )
                },
            )
        elif coordinator.device_type == HOOD:
            add_when_reported(
                coordinator,
                config_entry,
                async_add_entities,
                {
                    "hood_speed": lambda c=coordinator: HisenseSpeedSelect(
                        c,
                        "hood_speed",
                        ["off", "low", "medium", "high", "boost"],
                        c.client.set_speed,
                    )
                },
            )
    for coordinator in coordinators.values():
        if coordinator.device_type != "冰箱":
            continue
        async_add_entities([HisenseFridgeModeSelect(coordinator, WORK_MODE_DESCRIPTION)])
        _register_drawers(hass, config_entry, coordinator, async_add_entities)


def _legacy_drawer(old):
    """Resolve the old unique ID without relying on device report order."""
    if old is None:
        return None
    for field, spec in DRAWERS.items():
        if old.translation_key == spec.translation_key:
            return field
    if old.translation_key not in (None, "fridge_variation_mode_select"):
        return None

    # A shared label such as 母婴 cannot identify a protocol on its own.
    if not isinstance(old.capabilities, Mapping):
        return None
    options = old.capabilities.get("options")
    if not isinstance(options, (list, tuple)) or not all(isinstance(x, str) for x in options):
        return None
    matches = [
        field for field, spec in DRAWERS.items()
        if len(options) == len(spec.options) and set(options) == set(spec.options.values())
    ]
    return matches[0] if len(matches) == 1 else None


def _register_drawers(hass, entry, coordinator, add):
    """Keep discovery, the command lock and the old ID local to one appliance."""
    lock = asyncio.Lock()
    registry = er.async_get(hass)
    old_suffix = "variation_mode_select"
    device_key = slugify(coordinator.client.device_id)
    entity_id = registry.async_get_entity_id("select", DOMAIN, f"{old_suffix}_{device_key}")
    legacy = _legacy_drawer(registry.async_get(entity_id)) if entity_id else None

    def create(field):
        spec = DRAWERS[field]
        suffix = spec.suffix
        if field == legacy:
            existing = registry.async_get_entity_id("select", DOMAIN, f"{suffix}_{device_key}")
            if not existing:
                suffix = old_suffix
        return DrawerSelect(coordinator, field, lock, suffix)

    add_when_reported(
        coordinator, entry, add,
        {
            key: lambda field=key: create(field)
            for key, spec in DRAWERS.items()
            if not spec.experimental or coordinator.experimental
        },
    )


class DrawerSelect(HisenseEntity, SelectEntity):
    """One stable entity per valid property, even after delayed discovery."""

    def __init__(self, coordinator, field, lock, suffix):
        spec = DRAWERS[field]
        super().__init__(coordinator, suffix, suffix, spec.icon)
        self._attr_translation_key = spec.translation_key
        self._field = field
        self._labels = spec.options
        self._attr_options = list(self._labels.values())
        self._lock = lock

    @property
    def current_option(self):
        return self._labels.get(self.status.get(self._field))

    @property
    def available(self):
        return (
            super().available
            and self.coordinator.last_update_success
            and self.status.get("drawers_online") is True
            and self.current_option is not None
        )

    @property
    def extra_state_attributes(self):
        return {"drawer_field": self._field, "drawer_code": self.status.get(self._field)}

    async def async_select_option(self, option):
        if option not in self._attr_options:
            raise HomeAssistantError("无效的抽屉档位")
        code = next(k for k, label in self._labels.items() if label == option)
        async with self._lock:
            await self.coordinator.async_refresh()
            if not self.available:
                raise HomeAssistantError("未获取到有效的抽屉状态，未发送指令")
            if self.current_option == option:
                return
            accepted = await self.client.set_drawer(
                self._field, code, experimental=self.coordinator.experimental
            )
            if not accepted:
                raise HomeAssistantError(f"海信爱家未接受{self.name}设置，请在 App 中核对")
            # Send only once. Read back without changing other modes or local state.
            for delay in (2, 4, 6):
                await asyncio.sleep(delay)
                await self.coordinator.async_refresh()
                if self.available and self.current_option == option:
                    return
            raise HomeAssistantError(f"暂未确认{self.name}已切换，请在海信爱家核对，勿重复操作")


class HisenseFridgeModeSelect(HisenseEntity, SelectEntity):
    entity_description: SelectEntityDescription

    def __init__(self, coordinator, description: SelectEntityDescription):
        super().__init__(coordinator, description.key, description.key, description.icon)
        self.entity_description = description

    @property
    def options(self):
        return [WORK_MODE_LABELS[mode] for mode in self.client.supported_work_modes] + [
            CUSTOM_MODE
        ]

    @property
    def current_option(self) -> str | None:
        return self.client.work_mode_label

    async def async_select_option(self, option: str) -> None:
        label = "工作模式"
        if option == CUSTOM_MODE:
            ok = await self.client.clear_fridge_modes()
        else:
            ok = await self.client.select_fridge_mode(option)
        if ok:
            self.coordinator.async_update_from_client()
            return
        raise HomeAssistantError(f"Failed to set Hisense fridge {label} to {option}")


class HisenseSpeedSelect(HisenseEntity, SelectEntity):
    def __init__(self, coordinator, key, options, command):
        super().__init__(coordinator, key, key, "mdi:fan")
        self._attr_translation_key = key
        self._attr_options = options
        self._command = command

    @property
    def current_option(self):
        speed = self.status.get(self._attr_translation_key)
        if isinstance(speed, int) and 0 <= speed < len(self.options):
            return self.options[speed]
        return None

    @property
    def available(self):
        return super().available and self.current_option is not None

    async def async_select_option(self, option):
        if option not in self.options or not await self._command(self.options.index(option)):
            raise HomeAssistantError("Failed to set fan speed")
        self.coordinator.async_update_from_client()
