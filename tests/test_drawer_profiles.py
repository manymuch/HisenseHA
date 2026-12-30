"""Offline capability tests. Run with python -m unittest discover -s tests."""

import json
import sys
import unittest
from itertools import product
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "hisense"
KEEP, SPACE = "variaTempKeepFreshDrawer", "variationTempSpaceDrawer"
DRY, FRESH = "dryWetStoreDrawer", "freshMicroFrozenDrawer"
OLD_ID = "variation_mode_select_test"


class CoordinatorEntity:
    def __init__(self, coordinator):
        self.coordinator = coordinator

    @property
    def name(self):
        return self._attr_translation_key


class Description(NS):
    entity_category = icon = None
    entity_registry_enabled_default = True


# Import the real parser, discovery helper and platforms without HA or cloud access.
package = ModuleType("_drawer_protocol")
package.__path__ = [str(ROOT)]
with patch.dict(sys.modules, {
    "_drawer_protocol": package,
    "aiohttp": NS(ClientError=OSError),
    "cryptography.hazmat.primitives.ciphers": MagicMock(),
    "homeassistant.helpers": NS(entity_registry=NS(async_get=lambda hass: hass.registry)),
    "homeassistant.helpers.update_coordinator": NS(CoordinatorEntity=CoordinatorEntity),
    "homeassistant.util": NS(slugify=str, dt=None),
    "homeassistant.const": MagicMock(),
    "homeassistant.exceptions": NS(HomeAssistantError=RuntimeError),
    "homeassistant.components.select": NS(SelectEntity=object, SelectEntityDescription=NS),
    "homeassistant.components.sensor": MagicMock(SensorEntity=object, SensorEntityDescription=Description),
}):
    from _drawer_protocol import select, sensor
    from _drawer_protocol.devices.fridge import HiSenseFridge, _drawer_readings
    from _drawer_protocol.fridge_const import DRAWERS


class DrawerTests(unittest.TestCase):
    def test_all_combinations(self):
        for values in product([None, 0, 1, 2], repeat=len(DRAWERS)):
            with self.subTest(values=values):
                fields = dict(zip(DRAWERS, values))
                raw = {k: "--" if v is None else str(v) for k, v in fields.items()}
                expected = {k: v for k, v in fields.items() if v is not None}
                self.assertEqual(_drawer_readings(raw), expected)
                self.assertEqual(_drawer_readings(fields), expected)

    def test_unsupported(self):
        for invalid in (None, -1, 3, "3", "0x1", True, False, [], {}, 0.5, "NaN", "--"):
            self.assertEqual(_drawer_readings({"dryWetStoreDrawer": invalid}), {})
        self.assertEqual(_drawer_readings({"unknownDrawer": "1"}), {})

    def test_device_isolation(self):
        one = _drawer_readings({"dryWetStoreDrawer": "0"})
        two = _drawer_readings({"freshMicroFrozenDrawer": "2"})
        self.assertEqual(one, {"dryWetStoreDrawer": 0})
        self.assertEqual(two, {"freshMicroFrozenDrawer": 2})
        self.assertEqual(len({p.suffix for p in DRAWERS.values()}), len(DRAWERS))

    def test_translation_coverage(self):
        for path in ("strings.json", "translations/en.json", "translations/zh-Hans.json"):
            strings = json.loads((ROOT / path).read_text(encoding="utf8"))["entity"]
            names = set()
            for spec in DRAWERS.values():
                entry = strings["select"][spec.translation_key]
                if spec.experimental:
                    self.assertEqual(entry, strings["sensor"][spec.translation_key])
                prefix = "抽屉-" if "zh-Hans" in path else "Drawer - "
                self.assertTrue(entry["name"].startswith(prefix))
                self.assertEqual(set(entry["state"]), set(spec.options.values()))
                names.add(entry["name"])
            self.assertEqual(len(names), len(DRAWERS))

    def test_known_readings(self):
        for dry, micro, expected in (("0", "2", ("干货", "冰镇")), ("1", "0", ("中湿", "生鲜"))):
            raw = {"dryWetStoreDrawer": dry, "freshMicroFrozenDrawer": micro}
            values = _drawer_readings(raw)
            labels = tuple(DRAWERS[field].options[values[field]] for field in raw)
            self.assertEqual(labels, expected)


class DrawerRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def setup_fridge(self, old=None, experimental=False, existing=()):
        client = HiSenseFridge("", "test", "", None)
        client._send_aihome_action = AsyncMock(return_value=True)
        listeners = []
        def subscribe(fn):
            listeners.append(fn)
            return lambda: listeners.remove(fn)

        self.coord = NS(
            client=client, data={}, device_type="冰箱", last_update_success=True,
            experimental=experimental, async_refresh=AsyncMock(),
            async_add_listener=subscribe,
        )
        self.listeners = listeners
        self.unload = []
        entries = {uid: NS() for uid in existing}
        if old:
            entries[OLD_ID] = old
        registry = NS(
            async_get_entity_id=lambda domain, platform, uid: uid if uid in entries else None,
            async_get=entries.get,
        )
        hass = NS(registry=registry, data={"hisense": {"entry": {"test": self.coord}}})
        entry = NS(entry_id="entry", async_on_unload=self.unload.append)
        self.controls, self.sensors = [], []
        await select.async_setup_entry(hass, entry, self.controls.extend)
        await sensor.async_setup_entry(hass, entry, self.sensors.extend)
        return client

    def report(self, **states):
        self.coord.client._update_from_states(states)
        self.coord.data = self.coord.client.get_status()
        for listener in list(self.listeners):
            listener()

    def drawers(self):
        return [e for e in self.controls if isinstance(e, select.DrawerSelect)]

    async def test_old_automation_targets_same_command_in_any_order(self):
        for field, labels, command in (
            (KEEP, ["冰鲜", "零度", "母婴"], "SetVariaTempKeepFreshDrawer"),
            (SPACE, ["原鲜", "0℃养鲜", "母婴"], "SetVariationTempSpaceDrawer"),
        ):
            for first in (KEEP, SPACE, None):
                with self.subTest(field=field, first=first):
                    old = NS(translation_key="fridge_variation_mode_select",
                             capabilities={"options": labels})
                    client = await self.setup_fridge(old)
                    if first:
                        self.report(onlineStatus=1, **{first: 0})
                    both = {KEEP: 0, SPACE: 0}
                    self.report(onlineStatus=1, **both)
                    self.assertEqual(len(self.drawers()), 2)
                    target, = [e for e in self.drawers() if e._attr_unique_id == OLD_ID]
                    self.assertEqual(target._field, field)
                    # First refresh is preflight, second is the readback.
                    async def confirm():
                        if self.coord.async_refresh.await_count == 2:
                            self.report(onlineStatus=1, **{**both, field: 2})

                    self.coord.async_refresh.side_effect = confirm
                    with patch("asyncio.sleep", new=AsyncMock()):
                        await target.async_select_option("母婴")
                    client._send_aihome_action.assert_awaited_once_with(
                        "connector.device.command." + command, {field: {"value": 2}}
                    )

    async def test_specific_key_wins_and_existing_id_is_preserved(self):
        old = NS(translation_key="fridge_drawer_keep_fresh",
                 capabilities={"options": ["原鲜", "0℃养鲜", "母婴"]})
        await self.setup_fridge(old)
        self.report(onlineStatus=1, **{SPACE: 1, KEEP: 0})
        target, = [e for e in self.drawers() if e._attr_unique_id == OLD_ID]
        self.assertEqual(target._field, KEEP)
        await self.setup_fridge(old, existing=["keep_fresh_drawer_select_test"])
        self.report(onlineStatus=1, **{KEEP: 0})
        self.assertEqual(self.drawers()[0]._attr_unique_id, "keep_fresh_drawer_select_test")

    async def test_ambiguous_registry_never_rebinds(self):
        for key, caps in ((None, None), ("fridge_variation_mode_select", {}),
                          ("fridge_variation_mode_select", {"options": ["母婴"]})):
            await self.setup_fridge(NS(translation_key=key, capabilities=caps), experimental=True)
            self.report(onlineStatus=1, **{field: 1 for field in DRAWERS})
            ids = {e._attr_unique_id for e in self.drawers()}
            self.assertEqual(ids, {spec.suffix + "_test" for spec in DRAWERS.values()})

    async def test_only_current_valid_online_reading_allows_write(self):
        client = await self.setup_fridge()
        for states in (
            *({SPACE: 0, "onlineStatus": v} for v in (2, -1, "2", "-1", 0, "--", None)),
            {SPACE: 0}, {KEEP: 1, "onlineStatus": 1}, {SPACE: "--", "onlineStatus": 1},
        ):
            with self.subTest(states=states):
                self.report(onlineStatus=1, **{SPACE: 0})
                target = self.drawers()[0]
                self.assertTrue(target.available)
                self.report(**states)
                self.assertFalse(target.available)
                with self.assertRaises(RuntimeError):
                    await target.async_select_option("母婴")
                self.assertFalse(await client.set_drawer(SPACE, 2))
                client._send_aihome_action.assert_not_called()

    async def test_dual_drawer_summary_is_read_only_and_yields_to_legacy(self):
        client = await self.setup_fridge()
        self.report(onlineStatus=1, **{DRY: 0, FRESH: 1})
        summary, = [e for e in self.sensors if e.entity_description.key == "variation_mode"]
        self.assertEqual(summary.native_value, "干货 · 零度")
        self.assertNotIn("variation_mode_id", self.coord.data)
        self.assertFalse(await client.set_variation_mode("母婴"))
        self.report(onlineStatus=1, **{DRY: 0})
        self.assertFalse(summary.available)
        self.report(onlineStatus=1, **{DRY: 0, FRESH: 2, SPACE: 0})
        self.assertEqual(summary.native_value, "原鲜")
        self.assertEqual(self.coord.data["variation_mode_id"], 0)
        client._send_aihome_action.assert_not_called()

    async def test_unload_stops_late_discovery(self):
        await self.setup_fridge(experimental=True)
        self.report(onlineStatus=1, **{DRY: 0})
        for unsubscribe in self.unload:
            unsubscribe()
        self.report(onlineStatus=1, **{FRESH: 1})
        self.assertFalse(self.listeners)
        self.assertEqual([e._field for e in self.drawers()], [DRY])

    async def test_experimental_controls_and_delayed_readings(self):
        for enabled in (False, True):
            client = await self.setup_fridge(experimental=enabled)
            self.assertFalse(self.drawers())
            self.report(onlineStatus="1", **{DRY: "0"})
            for _ in range(2):
                self.report(onlineStatus=1, **{DRY: 0, FRESH: 2, KEEP: 0, SPACE: 1})
            readings = [e for e in self.sensors if e.entity_description.key in DRAWERS]
            self.assertEqual([e.native_value for e in readings], ["干货", "冰镇"])
            self.assertEqual(len(self.drawers()), 4 if enabled else 2)
            expected = set(DRAWERS) if enabled else {KEEP, SPACE}
            self.assertEqual({e._field for e in self.drawers()}, expected)
            self.assertFalse(self.listeners)
            self.assertFalse(await client.set_drawer(DRY, 1))
            self.assertFalse(await client.set_drawer(FRESH, 0))
            self.report(onlineStatus=1, **{DRY: 1})
            self.assertFalse(readings[1].available)
            client._send_aihome_action.assert_not_called()
            if enabled:
                with patch("asyncio.sleep", new=AsyncMock()), self.assertRaises(RuntimeError):
                    await self.drawers()[0].async_select_option("干货")
                client._send_aihome_action.assert_awaited_once_with(
                    "connector.device.command.SetDryWetStoreDrawer", {DRY: {"value": 0}}
                )
                self.assertEqual(readings[0].native_value, "中湿")
