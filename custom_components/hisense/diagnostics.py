"""Minimal support data. Never serialize raw responses, entries or names."""

import re

from .const import DOMAIN
from .profiles import KNOWN_MODELS

# Only include protocol identifiers and non-identifying numeric readings.
_FIELDS = {
    "power_on",
    "online",
    "run_state",
    "phase",
    "program",
    "fault",
    "remaining_minutes",
    "desired_temperature",
    "indoor_temperature",
    "water_temperature",
    "water_target",
    "current_temperature",
    "target_temperature",
    "outdoor_temperature",
    "hvac_mode_id",
    "fan_mode_id",
    "auto_wind",
    "fresh_air",
    "fresh_air_speed",
    "fresh_air_mode",
    "fresh_air_auto",
    "up_down_wind",
    "real_time_power",
    "compressor_frequency",
    "indoor_humidity",
    "volume",
    "is_volume_muted",
    "hood_light",
    "hood_speed",
    "protocol_payload_length",
}


def _code(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.+-]{0,95}", value):
        return None
    if re.search(r"\d{8,}|[0-9a-fA-F]{12,}", value):
        return None
    return value


def profile_summary(info):
    return {key: _code(info.get(key)) for key in ("category", "product")}


async def async_get_config_entry_diagnostics(hass, entry):
    coordinators = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    devices = []
    for info in entry.data["devices"]:
        coordinator = coordinators.get(info["device_id"])
        device = profile_summary(info)
        device["type"] = info.get("device_type") or info.get("profile")
        if info.get("model") in KNOWN_MODELS:
            device["model"] = info["model"]
        device["loaded"] = coordinator is not None
        if coordinator is not None:
            client = coordinator.client
            keys = getattr(client, "state_keys", None) or getattr(client, "properties", {})
            device["fields"] = sorted(key for key in keys if _code(key))
            device["last_read_successful"] = coordinator.last_update_success
            device["state"] = {
                key: value
                for key, value in (coordinator.data or {}).items()
                if key in _FIELDS and isinstance(value, (bool, int, float)) and abs(value) < 10**7
            }
        devices.append(device)
    return {
        "region": entry.data.get("region", "CN"),
        "devices": devices,
        "unsupported": [profile_summary(item) for item in entry.data.get("unsupported", [])],
    }
