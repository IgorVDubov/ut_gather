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

                aggregate = get("2130")
                variants = [get(str(i)) for i in (2111, 2114, 2109, 2117, 2106)]
                for variant in variants:
                    assert not hasattr(variant.args, "counters_data")
                for i, cid in enumerate((2112, 2113, 2115, 2116, 2104, 2105, 2118, 2119, 2107, 2108)):
                    channel = get(str(cid))
                    channel.dost = True
                    if i % 2:
                        channel.result_in = i + 1
                    else:
                        channel.result = i + 1
                from types import SimpleNamespace
                from gathercore.consts import Direction

                switches = get("kart_switches")

                def select_route(bits, valid=True):
                    switches.databus_data = SimpleNamespace(
                        direction=Direction.READ, result=bits, dost=valid, error=None
                    )
                    switches._execute()

                modes = ("B", "C", "BC", "Z", "BCZ")
                desc = get_device_descriptor(data, "cardboard")
                assert desc["params"]["mode"]["value_type"] == "string"
                flows = ("B", "C", "BC", "BZ", "BCZ")
                for active, mode, flow in zip(variants, modes, flows, strict=True):
                    select_route([ch in flow for ch in "BCZ"] + [False] * 5)
                    for variant in variants:
                        variant.dost = True
                        variant.result_in = 3 if variant is active else 2
                    aggregate._execute()
                    get("cardboard_state")._execute()
                    snapshot = resolve_gc_point(data, "cardboard_state.result")
                    assert snapshot["state"] == 3
                    assert len(snapshot["metrics"]) == 13
                    assert snapshot["metrics"]["flow"] == {"value": flow, "dost": True}
                    assert snapshot["metrics"]["mode"] == {"value": mode, "dost": True}
                    assert snapshot["metrics"]["sheets_meters"] == {"value": 4, "dost": True}
                    assert snapshot["metrics"]["sheets_cuts"] == {"value": 6, "dost": True}
                    if active is variants[0]:
                        start = snapshot["state_since"]
                    assert start and start == snapshot["state_since"]

                def route():
                    aggregate._execute()
                    get("cardboard_state")._execute()
                    return resolve_gc_point(data, "cardboard_state.result")["metrics"]["mode"]

                variants[0].result_in = 3  # B and BCZ overlap
                assert route() == {"value": None, "dost": False}
                variants[0].dost = False
                assert route() == {"value": None, "dost": False}
                variants[0].dost = True
                variants[0].result_in = variants[-1].result_in = 2
                assert route() == {"value": "IDLE", "dost": True}
                variants[2].result_in = 3
                assert route() == {"value": "BC", "dost": True}

                variants[2].result_in, variants[3].result_in = 2, 3
                for bits, valid, expected in (
                    ([0, 1, 1], True, "CZ"), ([1, 0, 1], True, "BZ"),
                    ([0, 1, 0], True, None), ([1, 1, 1], True, None),
                    ([0, 0, 1], True, None), ([1, 0], True, None),
                    ([0, 1, 1], False, None),
                ):
                    select_route(bits, valid)
                    assert route()["value"] == "Z"
                    metrics = get("cardboard_state").result["metrics"]
                    assert metrics["flow"] == {"value": expected, "dost": expected is not None}
                    if expected == "CZ":
                        assert [metrics[k]["value"] for k in ("b_on", "c_on", "z_path")] == [False, True, True]
                    if not valid:
                        assert not metrics["b_on"]["dost"]
                with patch("handlers.cardboard.db_put_state") as save:
                    get("2115").dost = False
                    aggregate.args.db_write_counters_counter_last = -1
                    aggregate._execute()
                    assert not save.called and not any(aggregate.args.counters_reset)
                    get("2115").result = None
                    get("2116").result_in = None
                    get("2104").result = None
                    get("2104").dost = False
                    aggregate._execute()
                    records = [call.args[1] for call in save.call_args_list]
                    assert [(r["id"], r["length"]) for r in records] == [
                        (2131, 1), (2132, 2), (2104, 0), (2105, 6),
                        (2118, 7), (2119, 8), (2107, 9), (2108, 10),
                    ]
                    assert all(get(str(i) + "_reset").result_in for i in (2111, 2114, 2103, 2117, 2106))
                    aggregate._execute()
                    assert save.call_count == 8
                    get("cardboard_state")._execute()
                    metrics = get("cardboard_state").result["metrics"]
                    for key, value in (("sheets_meters", 1), ("sheets_cuts", 2), ("bc_meters", 0)):
                        assert metrics[key] == {"value": value, "dost": True}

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
                speed.args.move = False
                for second, ai, moving, frequency in [
                    (0, 10, False, 0), (1, 79, True, 1),
                    (92, 79, True, 0), (93, 10, False, 0),
                    (94, 79, True, 1), (95, 0, False, 1), (124, 79, True, 2),
                ]:
                    speed.result_in = [ai]
                    with patch("handlers.lib.time.monotonic", return_value=second):
                        speed._call_handlers()
                    saip._execute()
                    metrics = saip.result["metrics"]
                    assert metrics["conveyor_move"]["value"] is moving
                    assert metrics["form_frequency"]["value"] == frequency
                speed.dost = False
                saip._execute()
                assert saip.result["metrics"]["conveyor_move"] == {"value": None, "dost": False}
                json.dumps([sample, desc], allow_nan=False)
            finally:
                app.loop.run_until_complete(asyncio.sleep(0))
                app.loop.close()
                asyncio.set_event_loop(None)
