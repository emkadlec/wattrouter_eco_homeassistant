"""Offline smoke tests. Requires Jinja2 and PyYAML, but no HA or hardware."""
import importlib.util
import math
import os
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import yaml
from jinja2 import StrictUndefined
from jinja2.sandbox import ImmutableSandboxedEnvironment

ROOT = Path(__file__).resolve().parents[1]
PHASES = [f"sensor.wattrouter_eco_power_l{i}" for i in (1, 2, 3)]


def is_number(value):
    try:
        return math.isfinite(float(value))
    except (ValueError, TypeError):
        return False


def render(template, states, date="2027-01-15"):
    env = ImmutableSandboxedEnvironment(undefined=StrictUndefined)
    return env.from_string(template).render(
        states=lambda key: states.get(key, "unknown"),
        is_number=is_number,
        now=lambda: datetime.fromisoformat(date),
    ).strip()


def config(name):
    return yaml.safe_load((ROOT / "homeassistant" / name).read_text())


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.raw = config("configuration.yaml")
        self.calibration = config("import_calibration.yaml")
        self.estimate = self.calibration["template"][0]["sensor"][0]

    def test_examples(self):
        for phases, expected in [
            ((0, 0, 0), 0),
            ((580, 420, 320), 0),
            ((-580, -420, -320), 1444.51),
            ((-2200, 0, 0), 2324.51),
            ((-3680, 0, 0), 3686.11),
            ((-4000, 0, 0), 3980.51),
            ((500, -600, -400), 1055.68),
            ((-100, 0, 0), 162.25),
            ((0, -100, 0), 127.84),
            ((-9000, 0, 0), 8648.51),
        ]:
            with self.subTest(phases=phases):
                states = dict(zip(PHASES, map(str, phases)))
                self.assertEqual(render(self.estimate["availability"], states), "True")
                self.assertAlmostEqual(float(render(self.estimate["state"], states)), expected, places=2)

    def test_original_power(self):
        templates = {s["unique_id"]: s for s in self.raw["template"][0]["sensor"]}
        states = dict(zip(PHASES, ("500", "-600", "-400")))
        for key, expected in [("house_import_power", 1000), ("house_export_power", 500)]:
            sensor = templates[key]
            self.assertEqual(render(sensor["availability"], states), "True")
            self.assertEqual(float(render(sensor["state"], states)), expected)

    def test_unavailable_inputs(self):
        templates = self.raw["template"][0]["sensor"] + [self.estimate]
        states = {**dict(zip(PHASES, ("-580", "-420", "-320"))),
                  "sensor.PV_PRODUCTION_POWER_ENTITY": "26",
                  "sensor.house_export_power": "0",
                  "sensor.house_import_power": "1320"}
        for template in templates:
            self.assertEqual(render(template["availability"], states), "True")
            for key in states:
                if key in template["availability"]:
                    for invalid in ("unknown", "unavailable", "nan"):
                        with self.subTest(sensor=template["name"], invalid=invalid, key=key):
                            self.assertEqual(render(template["availability"], {**states, key: invalid}), "False")

    def test_integral_and_utility_meter_wiring(self):
        integral = self.calibration["sensor"][0]
        self.assertEqual(integral["source"], self.estimate["default_entity_id"])
        self.assertEqual((integral["unit_prefix"], integral["unit_time"], integral["method"]),
                         ("k", "h", "left"))
        for meter in self.calibration["utility_meter"].values():
            self.assertEqual(meter["source"], "sensor.wattrouter_import_estimated_energy")
            self.assertFalse(meter["periodically_resetting"])

    def test_dashboard_dates_and_unavailable(self):
        card = config("import_comparison_card.yaml")["content"]
        states = {"sensor.house_import_power": "1320",
                  "sensor.wattrouter_import_estimated_power": "1444.51",
                  "sensor.house_import_daily": "10",
                  "sensor.wattrouter_import_estimated_daily": "11",
                  "sensor.house_import_monthly": "100",
                  "sensor.wattrouter_import_estimated_monthly": "110"}
        out = render(card, states)
        self.assertIn("| Difference | +124.51 | — | — |", out)
        card = card.replace("first_day = ''", "first_day = '2027-01-15'").replace(
            "first_month = ''", "first_month = '2027-02-01'")
        self.assertIn("| Difference | +124.51 | +1.0000 | — |", render(card, states))
        self.assertIn("| Difference | +124.51 | +1.0000 | +10.0000 |",
                      render(card, states, "2027-02-01"))
        out = render(card, {**states, "sensor.house_import_power": "0",
                            "sensor.wattrouter_import_estimated_daily": "unavailable"})
        self.assertIn("| Relative change | — | — | — |", out)


class BridgeTests(unittest.TestCase):
    def load_bridge(self, mqtt_client_class=None, env=None):
        # No external communication: substitute both device libraries.
        mqtt_client = types.ModuleType("paho.mqtt.client")
        mqtt_package = types.ModuleType("paho.mqtt")
        paho = types.ModuleType("paho")
        mqtt_package.client = mqtt_client
        paho.mqtt = mqtt_package
        serial = types.ModuleType("serial")
        mqtt_client.Client = mqtt_client_class
        spec = importlib.util.spec_from_file_location("wr_mqtt", ROOT / "tools" / "wr_mqtt.py")
        bridge = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"serial": serial, "paho": paho,
                                      "paho.mqtt": mqtt_package, "paho.mqtt.client": mqtt_client}), \
             patch.dict(os.environ, env or {}, clear=True):
            spec.loader.exec_module(bridge)
        return bridge

    def test_polling_interval_default_and_override(self):
        self.assertEqual(self.load_bridge().INTERVAL, 1.0)
        self.assertEqual(self.load_bridge(env={"WR_INTERVAL": "5.0"}).INTERVAL, 5.0)
        self.assertEqual(self.load_bridge(env={"WR_INTERVAL": "2.5"}).INTERVAL, 2.5)

    def test_availability_follows_serial_reads(self):
        messages = []

        class FakeClient:
            def username_pw_set(self, *args): pass
            def will_set(self, *args, **kwargs): pass
            def connect(self, *args): pass
            def loop_start(self): pass
            def publish(self, topic, payload, **kwargs):
                messages.append((topic, payload, kwargs.get("retain", False)))

        bridge = self.load_bridge(FakeClient)
        sample = dict.fromkeys(bridge.SENSORS, 0)
        sample["ssr1_state"] = 0
        with patch.object(bridge, "open_serial", return_value=object()), \
             patch.object(bridge, "read_all", side_effect=[sample, None, sample, KeyboardInterrupt]), \
             patch.object(bridge.time, "sleep"):
            with self.assertRaises(KeyboardInterrupt):
                bridge.main()
        status = [p for t, p, retain in messages if t == "wattrouter/status" and retain]
        self.assertEqual(status, ["offline", "online", "offline", "online"])


if __name__ == "__main__":
    unittest.main()
