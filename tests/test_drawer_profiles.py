"""Offline capability tests. Run with python -m unittest discover -s tests."""

import json
import sys
import types
import unittest
from itertools import product
from pathlib import Path

# Load just the pure protocol files without executing the integration entrypoint.
ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "hisense"
package = types.ModuleType("_drawer_protocol")
package.__path__ = [str(ROOT)]
sys.modules[package.__name__] = package

from _drawer_protocol.choice_capabilities import reported_choices
from _drawer_protocol.fridge_const import DRAWERS


class DrawerTests(unittest.TestCase):
    def test_all_combinations(self):
        for values in product([None, 0, 1, 2], repeat=len(DRAWERS)):
            with self.subTest(values=values):
                fields = dict(zip(DRAWERS, values))
                raw = {k: "--" if v is None else str(v) for k, v in fields.items()}
                expected = {k: v for k, v in fields.items() if v is not None}
                self.assertEqual(reported_choices(raw, DRAWERS), expected)
                self.assertEqual(reported_choices(fields, DRAWERS), expected)

    def test_unsupported(self):
        for invalid in (None, -1, 3, "3", "0x1", True, False, [], {}, 0.5, "NaN", "--"):
            self.assertEqual(reported_choices({"dryWetStoreDrawer": invalid}, DRAWERS), {})
        self.assertEqual(reported_choices({"unknownDrawer": "1"}, DRAWERS), {})

    def test_device_isolation(self):
        one = reported_choices({"dryWetStoreDrawer": "0"}, DRAWERS)
        two = reported_choices({"freshMicroFrozenDrawer": "2"}, DRAWERS)
        self.assertEqual(one, {"dryWetStoreDrawer": 0})
        self.assertEqual(two, {"freshMicroFrozenDrawer": 2})
        self.assertEqual(len({p.suffix for p in DRAWERS.values()}), len(DRAWERS))

    def test_translation_coverage(self):
        for path in ("strings.json", "translations/en.json", "translations/zh-Hans.json"):
            strings = json.loads((ROOT / path).read_text(encoding="utf8"))["entity"]["select"]
            names = set()
            for spec in DRAWERS.values():
                entry = strings[spec.translation_key]
                prefix = "抽屉-" if "zh-Hans" in path else "Drawer - "
                self.assertTrue(entry["name"].startswith(prefix))
                self.assertEqual(set(entry["state"]), set(spec.options.values()))
                names.add(entry["name"])
            self.assertEqual(len(names), len(DRAWERS))

    def test_known_readings(self):
        for dry, micro, expected in (("0", "2", ("干货", "冰镇")), ("1", "0", ("中湿", "生鲜"))):
            raw = {"dryWetStoreDrawer": dry, "freshMicroFrozenDrawer": micro}
            values = reported_choices(raw, DRAWERS)
            labels = tuple(DRAWERS[field].options[values[field]] for field in raw)
            self.assertEqual(labels, expected)
