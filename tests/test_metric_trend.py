from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from handlers.metric_trend import metric_trend


class TrendTest(TestCase):
    @patch("handlers.metric_trend.datetime")
    def test_bins(self, clock):
        args = SimpleNamespace(minutes=3, valid=True, bucket=None, count=0,
                               db_idx=3, db_queue=Mock(), low_id=1, mean_id=2, high_id=3)
        start = datetime(2026, 1, 1, 7)
        for minute, value, valid in [(0, 0, True), (1, 100, False), (2, 22, True),
                                     (3, None, False), (6, 7, True)]:
            clock.now.return_value = start.replace(minute=minute)
            args.data, args.valid = value, valid
            metric_trend(args)
        args.db_queue.put.assert_called_once()
        command = args.db_queue.put.call_args.args[0]
        self.assertIn("middle_3", command.query)
        self.assertEqual(command.params, (1, start, 0, 2, start, 11, 3, start, 22))
