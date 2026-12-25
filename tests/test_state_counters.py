import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "handlers"), *sys.path]):
    from state_processor import process_equipment_state


class CounterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 1)
        self.v = SimpleNamespace(
            current_state=None, candidate_state=None, candidate_timer_time=None,
            state_init=True, state=0, dost_lost_time=None, stop_signal=False,
            db_write_counter=2, db_write_counters_counter=4, db_write_counters_counter_last=0,
            m_id=2040, project_id=3, db_idx=3, db_queue=[], saved_state=None,
            saved_length=0, saved_time=None, min_length=0, dost_timeout=30,
            counters_data=[0, 42], counters_ids=[2041, 2042],
            counters_reset=[None],
        )

    def poll(self, valid=True):
        self.now += timedelta(seconds=1)
        process_equipment_state(self.v, 3 if valid else None, valid,
                                time_now=self.now, db_put_state=list.append)

    def test_schedules(self):
        v = self.v
        self.poll()
        self.assertEqual(v.db_queue, [])
        v.db_write_counter += 1
        self.poll()
        self.assertEqual([r["state"] for r in v.db_queue], [3])
        v.db_write_counters_counter += 1
        self.poll()
        self.assertEqual(v.counters_reset, [True])
        self.assertEqual(v.db_queue[1:], [
            dict(id=i, project_id=3, db_idx=3, time=self.now, state=7, length=n)
            for i, n in [(2041, 0), (2042, 42)]
        ])
        v.counters_reset[0] = None  # GatherCore acknowledges FC05
        self.poll()
        self.assertEqual(v.counters_reset, [None])
        self.assertEqual(len(v.db_queue), 3)

    def test_multiple_resets(self):
        v = self.v
        v.counters_data.append(5)
        v.counters_ids.append(2043)
        v.counters_reset = [None, None]
        self.poll(False)
        v.db_write_counters_counter += 1
        self.poll(False)
        self.assertEqual(len(v.db_queue), 3)
        self.assertEqual(v.counters_reset, [True, True])
        v.counters_reset[0] = None
        v.db_write_counters_counter += 1
        self.poll()
        self.assertEqual(len(v.db_queue), 3)
        self.assertEqual(v.counters_reset, [None, True])
        v.counters_reset[1] = None
        self.poll()
        self.assertEqual(len(v.db_queue), 6)
        self.assertEqual(v.counters_reset, [True, True])

    def test_wait_for_last_reset(self):
        v = self.v
        self.poll()
        v.db_write_counters_counter += 1
        self.poll()
        v.db_write_counters_counter += 1
        self.poll()
        self.assertEqual(len(v.db_queue), 2)
        v.counters_reset[0] = None
        v.counters_data = [2, 3]
        self.poll()
        self.assertEqual([r["length"] for r in v.db_queue], [0, 42, 2, 3])

    def test_software_counter_reset(self):
        v = self.v
        v.counters_data = [42]
        v.counters_ids = [2120]
        v.counters_reset = [False]
        self.poll()
        v.db_write_counters_counter += 1
        self.poll()
        self.assertEqual(v.counters_reset, [True])
        v.db_write_counters_counter += 1
        self.poll()
        self.assertEqual(len(v.db_queue), 1)
        v.counters_reset[0] = False
        v.counters_data[0] = 8
        self.poll()
        self.assertEqual([(r["id"], r["state"], r["length"]) for r in v.db_queue],
                         [(2120, 7, 42), (2120, 7, 8)])
        self.assertEqual(v.counters_reset, [True])

    def test_stop(self):
        self.poll()
        self.v.stop_signal = True
        self.poll()
        self.assertEqual(sum(r["state"] == 7 for r in self.v.db_queue), 2)
        self.assertEqual(self.v.counters_reset, [None])

    def test_stop_shared_reset_requires_all_commits(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock
        from gathercore.interfaces.db import DBInterface
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]):
            from dataconnector import db_put_state

        for failed_id in (2041, 2042, None):
            with self.subTest(failed_id=failed_id), TemporaryDirectory() as folder:
                v = self.v
                v.counters_reset = [None]
                v.stop_signal = True
                connection = Mock()
                v.db_queue = DBInterface("test", connection)
                v.db_queue.failure_dir = Path(folder)
                before = []

                def commit(query, params):
                    if params[2] == 7:
                        before.append((params[0], v.counters_reset[0]))
                        if params[0] == failed_id:
                            raise RuntimeError("unconfirmed")

                connection.commit_sql_query.side_effect = commit
                process_equipment_state(v, 3, True, time_now=self.now, db_put_state=db_put_state)
                self.assertEqual(v.counters_reset, [None])
                v.db_queue.process()
                self.assertEqual(before, [(2041, None), (2042, None)])
                self.assertEqual(v.counters_reset, [None if failed_id else True])

    def test_missing_value(self):
        self.poll()
        self.v.counters_data[0] = None
        self.v.db_write_counters_counter += 1
        self.poll()
        self.assertEqual(self.v.db_queue, [])
        self.assertEqual(self.v.counters_reset, [None])
        self.v.counters_data[0] = 4
        self.poll()
        self.assertEqual(len(self.v.db_queue), 2)

    def test_invalid_configuration(self):
        self.v.counters_ids.pop()
        with self.assertRaises(ValueError):
            self.poll()
        self.v.counters_ids.append(2042)
        self.v.counters_reset.clear()
        with self.assertRaises(ValueError):
            self.poll()

    def test_no_counters(self):
        del self.v.counters_data, self.v.db_write_counters_counter
        self.poll()
        self.poll()
        self.assertEqual(self.v.state, 3)
