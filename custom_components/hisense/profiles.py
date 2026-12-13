"""Map AIHome discovery metadata to stable, backwards-compatible device types."""

import re

from .const import ROOM_CONTROLLER_MODEL, ROOM_CONTROLLER_TYPE

AC = "空调"
UNKNOWN = "未适配设备"
HEAT_PUMP = "空气源热泵"
HOOD = "油烟机"
TV = "电视"
LAUNDRY = ("洗衣机", "干衣机")
CLIMATE_TYPES = (AC, HEAT_PUMP)

# Match specific appliances before generic substrings like "washer" and "空调".
_TYPE_HINTS = (
    (HEAT_PUMP, ("hsxc-fd01", "heatpump", "heat_pump", "heat pump", "空气源热泵", "空气能热泵")),
    (
        HOOD,
        ("cxw-180-e5s", "greasepump", "rangehood", "range_hood", "cookerhood", "油烟机", "吸烟机"),
    ),
    (TV, ("television", "smarttv", "smart_tv", "电视", "e3s pro+", "e5n-pro")),
    (AC, ("aircondition", "air_condition", "air condition", "空调")),
    ("冰箱", ("refrigerat", "fridge", "冰箱")),
    ("洗衣机", ("washer", "washing", "洗衣")),
    ("干衣机", ("dryer", "干衣", "烘干")),
    ("热水器", ("waterheater", "water_heater", "water heater", "热水器")),
)


KNOWN_MODELS = {"HSXC-FD01": HEAT_PUMP, "CXW-180-E5S": HOOD, "E3S Pro+": TV, "E5N-PRO": TV}


def known_model(device):
    """Match hardware model codes even if the user has renamed the device."""
    product = device.get("product") or {}
    for raw in (
        product.get("model"),
        product.get("code"),
        device.get("productCode"),
        device.get("model"),
        device.get("deviceModel"),
        device.get("deviceCode"),
        product.get("name"),
        device.get("deviceTypeName"),
        device.get("deviceName"),
        device.get("name"),
    ):
        if not isinstance(raw, str):
            continue
        compact = raw.upper().replace(" ", "")
        for model in KNOWN_MODELS:
            if model.upper().replace(" ", "") in compact:
                return model
    return None


def _device_type_from_name(device_type_name) -> str | None:
    if not isinstance(device_type_name, str):
        return None
    text = device_type_name.casefold()
    if re.search(r"dish[ ._-]*washer|洗碗", text):
        return None
    if re.search(r"(?<![a-z])tv(?![a-z])", text):
        return TV
    if re.search(r"\bhood\b", text):
        return HOOD
    return next((kind for kind, hints in _TYPE_HINTS if any(hint in text for hint in hints)), None)


def _device_type(device: dict) -> str | None:
    """Keep the original type-only lookup available to callers."""
    return device_profile(device)[0]


def device_profile(device: dict) -> tuple[str | None, str | None]:
    product = device.get("product") or {}
    category = device.get("categoryCode")
    if category == "connector.device.type.watersystem.central":
        codes = (product.get("code"), device.get("productCode"))
        if ROOM_CONTROLLER_MODEL in codes:
            return ROOM_CONTROLLER_TYPE, None
        if "hitachiWaterTemperatureController" in codes:
            return HEAT_PUMP, known_model(device)

    # Use only product metadata for broad keywords.
    fields = [
        category,
        device.get("deviceTypeName"),
        product.get("name"),
        product.get("code"),
        device.get("productCode"),
        product.get("model"),
        device.get("model"),
        device.get("deviceModel"),
        device.get("deviceCode"),
    ]
    text = " ".join(str(value or "") for value in fields)
    # Some controllers only include the hardware model in the displayed name.
    if model := known_model(device):
        return KNOWN_MODELS[model], model
    return _device_type_from_name(text), None


# Each option stores seconds. A value of zero disables background reads.
POLL_GROUPS = {
    AC: ("ac_interval", 0),
    HEAT_PUMP: ("ac_interval", 0),
    ROOM_CONTROLLER_TYPE: ("ac_interval", 0),
    "洗衣机": ("laundry_interval", 300),
    "干衣机": ("laundry_interval", 300),
    "冰箱": ("storage_interval", 60),
    "热水器": ("storage_interval", 60),
    TV: ("other_interval", 0),
    HOOD: ("other_interval", 0),
    UNKNOWN: ("generic_interval", 0),
}
EU_POLL = ("eu_interval", 300)
EXPERIMENTAL = "experimental_controls"
