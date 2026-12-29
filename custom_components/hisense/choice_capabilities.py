"""Device-local, allow-listed AIHome enum capabilities. No Home Assistant imports."""

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class ChoiceCapability:
    """Describe one wire property. No device name or model matching."""

    suffix: str
    translation_key: str
    icon: str
    command: str
    options: Mapping[int, str]


def reported_choices(states, profiles):
    """Return only recognized integer options from this report, including zero."""
    result = {}
    for field, profile in profiles.items():
        raw = states.get(field)
        if type(raw) is int:
            code = raw
        elif type(raw) is float and raw.is_integer():
            code = int(raw)
        elif isinstance(raw, str) and raw.strip() in {str(k) for k in profile.options}:
            code = int(raw)
        else:
            continue
        if code in profile.options:
            result[field] = code
    return result
