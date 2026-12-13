"""Public AIHome clients and their discovery registry."""

from .aihome import HiSenseLogin, _HiSenseDevice
from .const import ROOM_CONTROLLER_TYPE
from .devices.ac import HiSenseAC, HiSenseHeatPump, HiSenseRoomController
from .devices.fridge import HiSenseFridge
from .devices.generic import HiSenseGeneric
from .devices.hood import HiSenseHood
from .devices.laundry import HiSenseDryer, HiSenseWasher
from .devices.television import HiSenseTV
from .devices.water_heater import HiSenseWaterHeater
from .profiles import HEAT_PUMP, HOOD, TV, UNKNOWN, _device_type, _device_type_from_name

DEVICE_CLIENTS = {
    UNKNOWN: HiSenseGeneric,
    "空调": HiSenseAC,
    "冰箱": HiSenseFridge,
    "洗衣机": HiSenseWasher,
    "干衣机": HiSenseDryer,
    "热水器": HiSenseWaterHeater,
    ROOM_CONTROLLER_TYPE: HiSenseRoomController,
    HEAT_PUMP: HiSenseHeatPump,
    TV: HiSenseTV,
    HOOD: HiSenseHood,
}

__all__ = [
    "DEVICE_CLIENTS",
    "HiSenseLogin",
    "HiSenseAC",
    "HiSenseRoomController",
    "HiSenseWasher",
    "HiSenseDryer",
    "HiSenseFridge",
    "HiSenseWaterHeater",
    "HiSenseHeatPump",
    "HiSenseTV",
    "HiSenseHood",
    "HiSenseGeneric",
    "_HiSenseDevice",
    "_device_type",
    "_device_type_from_name",
]
