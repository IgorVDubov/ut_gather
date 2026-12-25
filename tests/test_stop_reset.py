"""Exercise the actual shutdown path with loopback FC05 and a fake DB connection."""
import asyncio
import socketserver
import sys
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from gathercore.channels.channelbase import channel_base_init
from gathercore.consts import Direction, InterfaceTypes, ModbusFuncs
from gathercore.databus.databus import DataBus
from gathercore.interfaces.db import DBInterface
from gathercore.mainloop import MainLoop
from gathercore.models import ModbusSourceParams, ModbusTCPInterfaceParams
from gathercore.sourcepool import SourcePool


class StopResetTest(unittest.IsolatedAsyncioTestCase):
    async def test_group_commits_then_one_fc05_echo_before_disconnect(self):
        root = Path(__file__).resolve().parents[1]
        with patch.object(sys, "path", [str(root), str(root / "handlers"), *sys.path]):
            from dataconnector import db_put_state
            from state_processor import _process_counters

        events = []

        class Echo(socketserver.StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(4)
                request = self.rfile.read(12)
                events.append(request[7:])
                self.wfile.write(request)
                events.append(self.rfile.read(1))

        with socketserver.TCPServer(("127.0.0.1", 0), Echo) as server:
            server.timeout = 4
            worker = threading.Thread(target=server.handle_request, daemon=True)
            worker.start()
            bus = DataBus()
            connection = Mock()
            connection.commit_sql_query.side_effect = lambda sql, params: events.append(params[0])
            bus.add_object("db", DBInterface("test", connection))
            interfaces = [dict(name="local", type=InterfaceTypes.MODBUS_TCP,
                               params=ModbusTCPInterfaceParams(*server.server_address))]
            params = ModbusSourceParams(Direction.WRITE, 1, 0, ModbusFuncs.WRITE_CO, 1,
                                        write_once=True)
            sources = [dict(name="out", interface="local", params=params)]
            pool = SourcePool(interfaces, sources, bus, 0.01)
            pool.stop_polling()

            def save(args):
                if args.stop_signal:
                    _process_counters(args, datetime.now(), db_put_state)

            config = [dict(name="output", source="out"),
                      dict(name="line", handler=save, args=dict(
                          state_init=False, project_id=3, db_idx=3, db_queue="databus.db",
                          counters_ids=[2041, 2042], counters_data=[634, 0],
                          counters_reset=["output.result_in"], db_write_counters_counter=0,
                          db_write_counters_counter_last=0, stop_signal=False))]
            base = channel_base_init(config, pool, bus)
            with patch.object(MainLoop, "set_tasks"):
                app = MainLoop(asyncio.get_running_loop(), bus, pool, base)
            interface = pool.interfaces[0]
            try:
                await asyncio.wait_for(interface.start(), 2)
                await app.stop_all()
                await app.stop_all()
                self.assertTrue(base.get_by_name("output").write_done)
            finally:
                if interface.connected:
                    interface.client.close()
                await asyncio.to_thread(worker.join, 5)
            self.assertEqual(events, [2041, 2042, bytes.fromhex("05 0000 ff00"), b""])
