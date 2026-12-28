"""Offline integration check with the local (gitignored) site configuration."""

# ruff: noqa: S101 -- assertions in integration tests
import asyncio
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    (ROOT / "scadaconfig.py").exists(), "requires site scadaconfig"
)
class SednaTest(unittest.TestCase):
    def test_counter_sources_match_history(self):
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            import scadaconfig as config
            from handlers.equipment_state import equipment_devices

        channels = {item["name"]: item for item in config.channels_config}
        devices = equipment_devices(config.channels_config)
        self.assertTrue(devices)
        for device in devices:
            name = device.descriptor["state"]["point"].split(".")[0]
            with self.subTest(channel=name):
                channel = channels[name]
                args = channel["args"]
                source = args["state"].removeprefix("@").split(".")[0]
                writer = channels[source]["args"]
                ids = writer.get("counters_ids", [])
                sources = writer.get("counters_data", [])
                metrics = [m for m in args["metrics"].values() if m["kind"] == "counter"]
                self.assertCountEqual(
                    [(m["counter_id"], m["value"].removeprefix("@")) for m in metrics],
                    list(zip(ids, sources, strict=True)),
                )
                for key, metric in args["metrics"].items():
                    if metric["kind"] == "counter":
                        meta = device.descriptor["params"][key]["meta"]
                        for field in ("counter_id", "title", "unit"):
                            self.assertEqual(meta[field], metric[field])

    def test_sedna(self):
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            import scadaconfig as config
            from handlers.equipment_state import equipment_devices
        from gathercore.app import app_builder
        from gathercore.webserver.gc_api.actions.device_descriptor import (
            get_device_descriptor,
        )
        from gathercore.webserver.gc_api.actions.point_resolver import (
            resolve_gc_point,
        )

        class Database:
            name = "db_interface"

            def process(self):
                raise AssertionError("No database processing in this test")

        with (
            patch("gathercore.app.MainLoop.set_tasks"),
            patch("gathercore.app.set_core_HTTP_server", return_value=None),
            patch("gathercore.app.setHTTPServer", return_value=None) as server,
            patch("gathercore.sourcepool.SourcePool.interface_manager"),
        ):
            app = app_builder(
                interfaces=config.interfaces,
                source_list=config.source_list,
                channels_config=config.channels_config,
                devices=equipment_devices(config.channels_config),
                databus_objects=[Database()],
                project_webserver_params={},
            )
            try:
                data = server.call_args.args[2]
                get = app.channel_base.get_by_name
                for name, mid in (("cocos", 2120), ("emmebi", 2030),
                                  ("synth", 2040), ("synth_ch", 2100)):
                    get(str(mid)).args.state = 2
                    expected = {}
                    if mid == 2120:
                        speed = get("2121")
                        speed.args.counter = 123
                        expected["production"] = 123
                    elif mid != 2030:
                        length, rolls, speed = [get(str(mid + n)) for n in (1, 2, 3)]
                        length.result, length.dost = 456, True
                        rolls.result_in, rolls.dost = 7, True
                        expected.update(production=456, rolls=7)
                    if mid != 2030:
                        speed.result, speed.dost = 12.5, True
                        expected["speed"] = 12.5
                    line = get(name + "_state")
                    line._execute()
                    desc = get_device_descriptor(data, name)
                    assert desc["meta"]["device_db_id"] == mid
                    snapshot = resolve_gc_point(data, desc["state"]["point"])
                    from gathercore.webserver.gc_api.actions.project_state import serialize_channel_state
                    assert "counters" not in serialize_channel_state(line)["meta"]
                    assert "counters" not in desc["meta"]
                    assert "meta" not in snapshot
                    assert snapshot["state"] == 2
                    assert snapshot["metrics"] == {
                        k: {"value": v, "dost": True} for k, v in expected.items()
                    }

                ch = get("sedna_state")
                assert ch in app.channel_base.get_project_channels(3)
                descriptor = get_device_descriptor(data, "sedna")
                assert descriptor["meta"]["device_db_id"] == 2010
                assert (
                    descriptor["params"]["production"]["meta"]["counter_id"] == 2010
                )
                get("2010").args.state = 3
                get("2010").args.current_state_time = datetime(
                    2026, 12, 24, 8, 15, 30, tzinfo=timezone.utc
                )
                count = get("sedna_counter")
                count.result_in, count.dost = 1248, True
                freq = get("sedna_frq")
                freq.result_in, freq.result, freq.dost = [1], 8.2, True
                ch._execute()
                snap = resolve_gc_point(data, descriptor["state"]["point"])
                assert snap == {
                    "state": 3,
                    "state_since": "2026-12-24T08:15:30+00:00",
                    "metrics": {
                        "production": {"value": 1248, "dost": True},
                        "fill_frequency": {"value": 8.2, "dost": True},
                        "fill_active": {"value": True, "dost": True},
                    },
                }
                json.dumps([snap, descriptor], allow_nan=False)
                count.dost = False
                freq.result_in = [0]
                ch._execute()
                assert ch.result["metrics"]["production"] == {
                    "value": None,
                    "dost": False,
                }
                assert ch.result["metrics"]["fill_active"]["value"] is False
                assert ch.result["state"] == 3
                assert count.result_in == 1248

                saip = get("saip_state")
                desc = get_device_descriptor(data, "saip")
                assert desc["meta"]["device_db_id"] == 2001
                assert desc["params"]["production"]["meta"]["counter_id"] == 2001
                get("2001").args.state = 3
                speed = get("saip_v_frq")
                speed.result_in, speed.result, speed.dost = [62], 4.5, True
                speed.args.move = True
                fill = get("saip_frq")
                fill.result_in, fill.result, fill.dost = [0], 4.2, True
                get("saip_counter").result_in, get("saip_counter").dost = 45, True
                saip._execute()
                sample = resolve_gc_point(data, desc["state"]["point"])
                assert sample["state"] == 3
                assert {k: v["value"] for k, v in sample["metrics"].items()} == {
                    "production": 45, "fill_active": False, "conveyor_move": True,
                    "form_frequency": 4.5, "fill_frequency": 4.2, "conveyor_speed": 62,
                }
                # Exercise the actual GC bindings and register store without opening a socket.
                from gathercore.interfaces.IO.modbus.tcp_server.exchangeserver import MBServerAdrMapInit
                from gathercore.interfaces.IO.modbus.tcp_server.modbus_server import MBServer, unpack_float

                mapping = config.mb_server_addr_map
                bindings = MBServerAdrMapInit(app.channel_base, mapping)
                mb = object.__new__(MBServer)
                mb.context = mb.mb_server_context_init(mapping)
                mb.id_map = mb.addr_map_2_id_map(mapping)
                for key, address, value in [
                    ("saip_v_frq.result_in", 58, 12.0),
                    ("saip_v_frq.args.max_ai", 315, 62.0),
                ]:
                    assert key in bindings
                    mb.setValue(key, value)
                    registers = mb.context[1].getValues(3, address, count=2)
                    assert unpack_float(registers, config.Order.ABCD) == value
                assert mb.block_limits[1]["hr"] >= 317
                speed.dost = False
                saip._execute()
                assert saip.result["metrics"]["conveyor_move"] == {"value": None, "dost": False}
                json.dumps([sample, desc], allow_nan=False)
            finally:
                app.loop.run_until_complete(asyncio.sleep(0))
                app.loop.close()
                asyncio.set_event_loop(None)
