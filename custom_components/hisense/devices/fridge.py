"""Refrigerator profiles and controls."""

from ..aihome import _as_bool, _as_flag, _as_number, _HiSenseDevice
from ..fridge_const import (
    DRAWERS,
    DBD_DEGERMING,
    FREEZE_SET_TEMP_MAX,
    FREEZE_SET_TEMP_MIN,
    FRIDGE_ALARM_CODES,
    MODE_SWITCH_OFF,
    MODE_SWITCH_ON,
    PARAM_DBD_DEGERMING,
    PARAM_FREEZE_SET_TEMPERATURE,
    PARAM_REFRIGERATOR_SET_TEMPERATURE,
    PARAM_VARIATION_TEMP_SPACE_DRAWER,
    REFRIGERATOR_SET_TEMP_MAX,
    REFRIGERATOR_SET_TEMP_MIN,
    SET_FREEZE_TEMPERATURE,
    SET_REFRIGERATOR_TEMPERATURE,
    UNSUPPORTED_ALARM_VALUE,
    VARIATION_TEMP_SPACE_VALUES,
    WORK_MODE_COMMANDS,
    WORK_MODE_LABELS,
    WORK_MODE_STATUS_KEYS,
)

_FRIDGE_MODE_ALIASES = {
    "smart": "SMART",
    "智能": "SMART",
    "智能模式": "SMART",
    "64": "SMART",
    "quick_cooling": "QUICK_COOLING",
    "quickcooling": "QUICK_COOLING",
    "速冷": "QUICK_COOLING",
    "速冷模式": "QUICK_COOLING",
    "65": "QUICK_COOLING",
    "daily": "DAILY",
    "日常": "DAILY",
    "super_frozen": "SUPER_FROZEN",
    "急冻": "SUPER_FROZEN",
    "holiday": "HOLIDAY",
    "假日": "HOLIDAY",
    "ai_eco": "AI_ECO",
    "ai节能": "AI_ECO",
    "ai_control_temp": "AI_CONTROL_TEMP",
    "ai恒温": "AI_CONTROL_TEMP",
    "quiet": "QUIET",
    "智能降噪": "QUIET",
}

#: 变温空间别名 → 数值（兼容中文标签与旧 API 英文名）
_FRIDGE_VARIATION_MODE_ALIASES = {
    "冰鲜": 0,
    "chilled": 0,
    "零度": 1,
    "baby_care": 2,
    "原鲜": 0,
    "originalfresh1": 0,
    "original_fresh": 0,
    "0°养鲜": 1,
    "0℃养鲜": 1,
    "0度养鲜": 1,
    "freshfood1": 1,
    "fresh_food": 1,
    "zero_c_fresh": 1,
    "母婴": 2,
    "infant1": 2,
    "infant": 2,
}


def _normalize_fridge_mode(mode_id):
    """Map a mode identifier (name/label/legacy int) to an internal mode."""
    if mode_id is None:
        return None
    if isinstance(mode_id, (int, float)):
        mode_id = str(int(mode_id))
    return _FRIDGE_MODE_ALIASES.get(str(mode_id).strip().lower())


def _normalize_variation_mode(mode_id):
    """Map a variation-drawer identifier to its numeric AIHome value."""
    if mode_id is None:
        return None
    if isinstance(mode_id, (int, float)):
        value = int(mode_id)
        return value if value in VARIATION_TEMP_SPACE_VALUES else None
    key = str(mode_id).strip()
    if key.isdigit() or (key.startswith("-") and key[1:].isdigit()):
        value = int(key)
        return value if value in VARIATION_TEMP_SPACE_VALUES else None
    return _FRIDGE_VARIATION_MODE_ALIASES.get(key.lower())


def _drawer_readings(states):
    """Only accept known integer codes from this report, including zero."""
    readings = {}
    for field, spec in DRAWERS.items():
        raw = states.get(field)
        if type(raw) is int:
            code = raw
        elif type(raw) is float and raw.is_integer():
            code = int(raw)
        elif isinstance(raw, str) and raw.strip() in {str(k) for k in spec.options}:
            code = int(raw)
        else:
            continue
        if code in spec.options:
            readings[field] = code
    return readings


class HiSenseFridge(_HiSenseDevice):
    """Hisense AIHome refrigerator: named-state reads and control commands.

    State is read from the AIHome ``detail`` response ``states`` mapping by key
    (never by parsing the legacy comma-separated status array). For drawer
    commands and experimental flags see :mod:`custom_components.hisense.fridge_const`.
    """

    #: 状态键 → 内部状态字段（温度：设定 / 实际 / 显示 三种前缀严格区分）
    _SET_TEMPERATURE_KEYS = (
        "refrigeratorSetTemperature",
        "setTemperature.refrigerator",
    )
    _FREEZE_SET_TEMPERATURE_KEYS = (
        "freezeSetTemperature",
        "setTemperature.freeze",
    )

    def _parse_detail(self, result):
        self.status["drawers_online"] = False
        if not self._success(result):
            return None
        payload = result["payload"]
        device = payload.get("device") or {}
        if not isinstance(device, dict):
            return None
        states = device.get("states") or payload.get("states") or {}
        if not isinstance(states, dict) or not states:
            return None
        # reportTime 是设备最后一次上报云端的时间（无时区的本地时间串）。
        # 它不在 states 里、也不参与离线降级：设备离线时它停在旧值，
        # 正好反映「手上这份数据有多旧」，所以无论在线离线都照常记录。
        report_time = device.get("reportTime") or payload.get("reportTime")
        if isinstance(report_time, str) and report_time:
            self.status["report_time"] = report_time
        fresh_keys = self._update_from_states(states) or set()
        self._reconcile_pending_status(fresh_keys)
        return self.get_status() if self.status else None

    def _update_from_states(self, states: dict):
        """Parse the named AIHome states map into internal status fields."""

        def value(*keys, default=None):
            for key in keys:
                if key in states:
                    return states[key]
            return default

        def number(*keys):
            raw = value(*keys)
            return None if raw in (None, "--") else _as_number(raw)

        def flag(*keys):
            raw = value(*keys)
            return None if raw in (None, "--") else _as_bool(raw)

        # 离线降级：设备离线时 detail 返回的是云端缓存，告警/故障位可能被写成
        # "0"、部分键可能整段缺失、甚至全部变成 "--"。如果照常解析，会得出
        # 「全部告警正常」「这些功能都不支持」两个错误结论，后者还会在重启后
        # 把对应实体永久删掉。所以离线时只认 onlineStatus，其余字段保持上一次
        # 在线时的值（实体侧统一置为 unavailable，不会把旧值当成现状展示）。
        online = _as_flag(states.get("onlineStatus"))
        self.status["drawers_online"] = online is True
        if online is False:
            self.status["online"] = False
            return {"online"}

        # 除菌：layout 第 18-21 栏把三个键列为同一功能的备选上报名，实测只有
        # dBDDegerming 跟随 DBDDegerming 命令变化（1=运行中 / 0=停止），
        # cleanerSwitch 开后不跟关，degermingSwitch 恒 0。所以实体只绑前者，
        # 另两个保留原始值放属性备查。
        degerming_bits = {
            "degermingSwitch": flag("degermingSwitch"),
            "cleanerSwitch": flag("cleanerSwitch"),
            "dBDDegerming": flag("dBDDegerming"),
        }
        degerming_active = degerming_bits["dBDDegerming"]
        updates = {
            # 温度：设定值（number 可写）
            "refrigerator_temperature": number(*self._SET_TEMPERATURE_KEYS),
            "freezer_temperature": number(*self._FREEZE_SET_TEMPERATURE_KEYS),
            # 温度：实际值（sensor 只读）
            "refrigerator_real_temperature": number("refrigeratorRealTemperature"),
            "freezer_real_temperature": number("freezeRealTemperature"),
            # 温度：面板显示值（sensor 只读，诊断用）
            "display_refrigerator_temperature": number("displayTemperature.refrigerator"),
            "display_freezer_temperature": number("displayTemperature.freeze"),
            # 开关 / 在线
            "power_on": flag("refrigeratorOn"),
            "online": online,
            # 压缩机频率（Hz）：0 = 停机，是"到底有没有在制冷"的直接证据
            "compressor_frequency": number("compressorFrequency"),
            # 模式：用布尔位（跨机型稳定）。workMode 总编码本机是 0/3/--，
            # 旧固件是 64/65，编码不统一，不用于读状态。
            "smart_mode": flag("workMode.Smart"),
            "daily_mode": flag("workMode.Daily"),
            "super_frozen_mode": flag("workMode.SuperFrozen"),
            "holiday_mode": flag("workMode.Holiday"),
            "ai_eco_mode": flag("aiEcoSwitch"),
            "ai_control_temp_mode": flag("workMode.AIControlTemp"),
            "quiet_mode": flag("quietModeSwitch"),
            "quick_cooling_mode": flag("workMode.QuickCooling"),
            # 净化 / 除菌
            "degerming_bits": degerming_bits,
            "degerming_active": degerming_active,
            "degerming_switch": degerming_bits["degermingSwitch"],
            "cleaner_switch": degerming_bits["cleanerSwitch"],
        }

        # Process each report independently. Registration is sticky, but a
        # missing/invalid field must never leave a cached value writable.
        self.status.pop("variation_mode", None)
        self.status.pop("variation_mode_id", None)
        readings = _drawer_readings(states)
        for field in DRAWERS:
            self.status.pop(field, None)
        updates.update(readings)

        # Keep the original variation sensor and its protocol priority.
        # The new drawers each expose their own read-only sensor.
        for field in ("variaTempKeepFreshDrawer", PARAM_VARIATION_TEMP_SPACE_DRAWER):
            if field in readings:
                code = readings[field]
                updates["variation_mode"] = DRAWERS[field].options[code]
                updates["variation_mode_id"] = code
                break
        else:
            # Preserve the read-only summary used by earlier dual-drawer installs.
            # A partial report must not turn it into an unrelated single setting.
            pair = ("dryWetStoreDrawer", "freshMicroFrozenDrawer")
            if all(field in readings for field in pair):
                updates["variation_mode"] = " · ".join(
                    DRAWERS[field].options[readings[field]] for field in pair
                )

        # 告警：detail 的 states 直接给出每个告警位。
        #   "0"  = 正常      → alarm_states[key] = False
        #   "1"  = 异常      → alarm_states[key] = True
        #   "--" = 机型不支持 → 记入 unsupported，对应实体显示 unavailable 并禁用
        #   缺失 = 本次响应不完整 → 只记入 missing，不当作不支持（否则会把
        #          有效实体永久禁用，再也回不来）
        alarm_states = {}
        unsupported_alarms = []
        missing_alarms = []
        for code in FRIDGE_ALARM_CODES:
            raw = states.get(code)
            if raw == "1":
                alarm_states[code] = True
            elif raw == "0":
                alarm_states[code] = False
            elif raw == UNSUPPORTED_ALARM_VALUE:
                # 机型明确不支持 → 实体保留但不可用，并写入实体注册表禁用
                unsupported_alarms.append(code)
            else:
                # 键缺失 → 只是这次没读到，下一次完整响应就会恢复
                missing_alarms.append(code)
        updates["alarm_states"] = alarm_states
        updates["unsupported_alarms"] = unsupported_alarms
        updates["missing_alarms"] = missing_alarms
        updates = {key: v for key, v in updates.items() if v is not None}
        self.status.update(updates)
        return set(updates)

    # ------------------------------------------------------------------
    # 控制
    # ------------------------------------------------------------------

    async def set_refrigerator_temperature(self, temperature: int):
        """Set the refrigerator (fridge) compartment target temperature."""
        temperature = self._clamp(
            temperature,
            REFRIGERATOR_SET_TEMP_MIN,
            REFRIGERATOR_SET_TEMP_MAX,
        )
        ok = await self._send_aihome_action(
            SET_REFRIGERATOR_TEMPERATURE,
            {PARAM_REFRIGERATOR_SET_TEMPERATURE: {"value": temperature}},
        )
        if ok:
            # 手动改温度会退出预设模式，同步清掉模式位
            self._set_pending_status(
                {
                    "refrigerator_temperature": temperature,
                    **(
                        {"smart_mode": False, "quick_cooling_mode": False}
                        if "SMART" in self.supported_work_modes
                        else {}
                    ),
                }
            )
        return ok

    async def set_freeze_temperature(self, temperature: int):
        """Set the freezer compartment target temperature.

        Per the cloud conflict table, ``SetTemperature.Freeze`` only conflicts with
        the Smart mode (``0``); QuickCooling (``3``) does *not* block freezer
        temperature, so we must not clear that bit here.
        """
        temperature = self._clamp(temperature, FREEZE_SET_TEMP_MIN, FREEZE_SET_TEMP_MAX)
        ok = await self._send_aihome_action(
            SET_FREEZE_TEMPERATURE,
            {PARAM_FREEZE_SET_TEMPERATURE: {"value": temperature}},
        )
        if ok:
            self._set_pending_status(
                {
                    "freezer_temperature": temperature,
                    **({"smart_mode": False} if "SMART" in self.supported_work_modes else {}),
                }
            )
        return ok

    async def set_work_mode(self, mode_id: int | str | None, *, enable: bool = True):
        """Enable or disable one preset working mode (legacy entry point)."""
        return await self.set_fridge_mode(mode_id, enable=enable)

    async def set_drawer(self, field: str, code: int, *, experimental: bool = False) -> bool:
        """Target exactly one currently reported field. No optimistic state."""
        spec = DRAWERS.get(field)
        if (
            spec is None
            or (spec.experimental and experimental is not True)
            or type(code) is not int
            or code not in spec.options
            or self.status.get("online") is not True
            or self.status.get("drawers_online") is not True
            or self.status.get(field) not in spec.options
        ):
            return False
        if self.status[field] == code:
            return True
        return await self._send_aihome_action(spec.command, {field: {"value": code}})

    @property
    def supported_work_modes(self):
        """Only expose new commands when their state bit was reported."""
        modes = [
            mode
            for mode in WORK_MODE_LABELS
            if self.status.get(WORK_MODE_STATUS_KEYS[mode]) is not None
        ]
        # Preserve the v1.7.8 defaults until the first usable mode report.
        if not any(mode in modes for mode in ("DAILY", "SUPER_FROZEN", "HOLIDAY")):
            return ["SMART", "QUICK_COOLING"]
        return modes

    @property
    def work_mode_label(self):
        for mode in ("QUICK_COOLING", "SUPER_FROZEN", "HOLIDAY", "DAILY", "SMART"):
            if self.status.get(WORK_MODE_STATUS_KEYS[mode]):
                return WORK_MODE_LABELS[mode]
        return "自定义"

    async def set_fridge_mode(self, mode_id: int | str | None, *, enable: bool = True):
        """Set a supported preset or an independent feature switch."""
        mode = _normalize_fridge_mode(mode_id)
        if mode is None:
            return False
        if mode not in WORK_MODE_LABELS:
            if self.status.get(WORK_MODE_STATUS_KEYS[mode]) is None:
                return False
        elif mode not in self.supported_work_modes:
            return False
        command, param = WORK_MODE_COMMANDS[mode]
        value = MODE_SWITCH_ON if enable else MODE_SWITCH_OFF
        ok = await self._send_aihome_action(command, {param: {"value": value}})
        if ok:
            updates = {WORK_MODE_STATUS_KEYS[mode]: bool(enable)}
            # The old Smart/QuickCooling protocol has confirmed exclusions.
            # Other models reconcile exclusions from the next cloud report.
            if (
                enable
                and mode in ("SMART", "QUICK_COOLING")
                and "SMART" in self.supported_work_modes
            ):
                updates.update(
                    {"smart_mode": mode == "SMART", "quick_cooling_mode": mode == "QUICK_COOLING"}
                )
            self._set_pending_status(updates)
        return ok

    async def select_fridge_mode(self, mode_id):
        """Clear only reported, active competing presets before selection."""
        mode = _normalize_fridge_mode(mode_id)
        if mode not in self.supported_work_modes:
            return False
        if self.supported_work_modes == ["SMART", "QUICK_COOLING"]:
            return await self.set_fridge_mode(mode)
        if not await self.clear_fridge_modes(except_mode=mode):
            return False
        return await self.set_fridge_mode(mode)

    async def clear_fridge_modes(self, *, except_mode=None):
        """Leave active presets without changing independent AI switches."""
        for mode in self.supported_work_modes:
            if mode != except_mode and self.status.get(WORK_MODE_STATUS_KEYS[mode]):
                if not await self.set_fridge_mode(mode, enable=False):
                    return False
        return True

    async def set_fridge_degerming(self, enabled: bool):
        """Start or stop the combined degerming + odor-removal cycle.

        One command drives both: after ``dBDDegerming=1`` the device reports
        ``dBDDegerming`` and ``cleanerSwitch`` as ``1`` together (the layout
        section is titled 离子除菌净味系统), which is why the control entity is
        named "除菌+净味".

        The command name has **no** ``Set`` prefix (unlike every other fridge
        command); ``SetDegermingSwitch`` / ``SetCleanerSwitch`` / ``SetDBDDegerming``
        all return ``notSupported``.
        """
        value = "1" if enabled else "0"
        ok = await self._send_aihome_action(
            DBD_DEGERMING,
            {PARAM_DBD_DEGERMING: {"value": value}},
        )
        if ok:
            self._set_pending_status({"degerming_active": bool(enabled)})
        return ok

    async def set_variation_mode(self, mode_id: int | str | None):
        """Legacy callers must not accidentally control an ambiguous drawer."""
        keys = [field for field in DRAWERS if field in self.status]
        if len(keys) != 1 or keys[0] not in (
            "variaTempKeepFreshDrawer", PARAM_VARIATION_TEMP_SPACE_DRAWER
        ):
            return False
        code = _normalize_variation_mode(mode_id)
        return code is not None and await self.set_drawer(keys[0], code)

    @staticmethod
    def _clamp(value, lower, upper):
        try:
            number = int(round(float(value)))
        except (TypeError, ValueError):
            return lower
        return max(lower, min(upper, number))
