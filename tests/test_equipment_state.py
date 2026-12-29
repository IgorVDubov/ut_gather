import json
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

from handlers.equipment_state import (
    build_equipment_descriptor,
    equipment_state,
    register_equipment_descriptors,
)
from gathercore.myexceptions import ConfigException
from gathercore.webserver.gc_api.actions.device_descriptor import get_device_descriptor
from gathercore.webserver.gc_api.routes import build_gc_api_routes


class EquipmentStateTest(unittest.TestCase):
    def setUp(self):
        self.metric = {
            "value": "@sensor.result",
            "dost": "@sensor.dost",
            "kind": "counter",
            "value_type": "number",
            "title": "Count",
            "unit": "pcs",
            "counter_id": 45,
        }
        self.config = {
            "name": "line_state",
            "handler": equipment_state,
            "meta": {
                "device_name": "line",
                "device_comment": "Line",
                "project_id": 3,
                "device_db_id": 12,
                "device_type": "production_line",
                "profile_name": "equipment_state",
                "profile_version": "1.0",
            },
            "args": {
                "result": "@self.result",
                "state": "@12.args.state",
                "state_since": "@12.args.current_state_time",
                "metrics": {"count": self.metric},
            },
        }

    def test_counter_metadata(self):
        items = []
        register_equipment_descriptors([self.config], items)
        self.assertNotIn("counters", self.config["meta"])
        self.assertNotIn("counters", items[0]["meta"])
        self.assertNotIn("counter_meta", self.config["args"])
        meta = items[0]["params"]["count"]["meta"]
        self.assertEqual((meta["counter_id"], meta["title"], meta["unit"]), (45, "Count", "pcs"))
        with patch.dict(self.metric, unit=""):
            with self.assertRaisesRegex(ConfigException, "unit"):
                build_equipment_descriptor(self.config)
        self.config["args"]["metrics"]["duplicate"] = dict(self.metric)
        with self.assertRaisesRegex(ConfigException, "counter_id"):
            build_equipment_descriptor(self.config)

    def test_descriptor(self):
        descriptor = build_equipment_descriptor(self.config)
        self.assertNotIn("@sensor", json.dumps(descriptor))
        self.assertEqual(descriptor["state"]["point"], "line_state.result")
        param = descriptor["params"]["count"]
        self.assertEqual(param["state_path"], "metrics.count.value")
        self.assertEqual(param["dost_path"], "metrics.count.dost")
        self.assertEqual(param["access"], "read")
        self.assertEqual(descriptor, build_equipment_descriptor(self.config))
        self.metric["counter_id"] += 1
        updated = build_equipment_descriptor(self.config)
        self.assertEqual(updated["params"]["count"]["meta"]["counter_id"], self.metric["counter_id"])
        self.assertNotEqual(param["meta"]["counter_id"], self.metric["counter_id"])

    def test_export_and_duplicates(self):
        self.config["meta"]["export"] = False
        items = []
        register_equipment_descriptors([self.config], items)
        with self.assertRaises(LookupError):
            get_device_descriptor(SimpleNamespace(device_descriptors=items), "line")
        with self.assertRaises(ConfigException):
            register_equipment_descriptors([self.config], items)

    def test_invalid_specs(self):
        for field in ("value", "dost", "title", "counter_id", "kind", "value_type"):
            with self.subTest(field=field):
                old = self.metric.pop(field)
                with self.assertRaisesRegex(ConfigException, "metrics.count"):
                    build_equipment_descriptor(self.config)
                self.metric[field] = old

    def test_empty_and_invalid_readings(self):
        args = SimpleNamespace(state=None, state_since=None, metrics={})
        equipment_state(args)
        self.assertEqual(args.result, {"state": 0, "state_since": None, "metrics": {}})
        for value in (None, float("nan"), float("inf"), [], [1, 2], "error"):
            args.metrics = {"count": dict(self.metric, value=value, dost=True)}
            equipment_state(args)
            self.assertEqual(
                args.result["metrics"]["count"], {"value": None, "dost": False}
            )
        args.metrics["count"]["value"] = 0
        equipment_state(args)
        self.assertEqual(args.result["metrics"]["count"], {"value": 0, "dost": True})


class DescriptorRouteTest(AsyncHTTPTestCase):
    def get_app(self):
        app = Application(build_gc_api_routes({"token": "test-token"}))
        app.data = SimpleNamespace(device_descriptors=[])
        return app

    def test_registered_descriptor(self):
        config = {
            "name": "line_state",
            "handler": equipment_state,
            "meta": {
                "device_name": "line",
                "device_comment": "Line",
                "project_id": 3,
                "device_db_id": 12,
                "device_type": "production_line",
                "profile_name": "equipment_state",
                "profile_version": "1.0",
            },
            "args": {
                "result": "@self.result",
                "state": "@12.args.state",
                "state_since": "@12.args.current_state_time",
                "metrics": {},
            },
        }
        register_equipment_descriptors([config], self._app.data.device_descriptors)
        response = self.fetch(
            "/gc-api/device-descriptor?instance=line",
            headers={"Authorization": "Bearer test-token"},
        )
        self.assertEqual(response.code, 200)
        descriptor = json.loads(response.body)["descriptor"]
        self.assertEqual(descriptor["schema_version"], 1)
        self.assertEqual(descriptor["profile_version"], "1.0")
        self.assertEqual(set(descriptor), {
            "schema_version", "device_type", "profile_name", "profile_version",
            "instance_key", "name", "state", "params", "meta",
        })
        self.assertEqual(descriptor["state"]["point"], "line_state.result")
