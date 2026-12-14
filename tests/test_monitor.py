import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from main import CycleReport
from monitor import observe
from storage import SeenStore


class Monitoring(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)
        self.notify = Mock(return_value=True)
        self.report = CycleReport(collected=3)
        self.sources = {"a": {"status": "ok"}, "b": {"status": "failed"}}

    def tick(self, seconds):
        return observe(self.db, self.report, self.sources, datetime.fromtimestamp(seconds, timezone.utc),
                       2.5, 2, self.notify)

    def test_partial_and_recovery(self):
        self.assertEqual(self.tick(0)["collection"], "partial")
        self.tick(1)
        self.tick(10)
        self.notify.assert_called_once()
        self.sources["b"]["status"] = "ok"
        self.tick(301)
        self.assertIn("Recuperadas: fonte-b", self.notify.call_args.args[0])

    def test_idle_and_stalled(self):
        self.sources.clear()
        self.tick(0)
        self.tick(1)
        self.notify.assert_not_called()
        self.report.selected = 1
        self.tick(2)
        self.tick(3)
        self.assertIn("sem-publicacao", self.notify.call_args.args[0])

    def test_failed_notification(self):
        self.notify.side_effect = TimeoutError()
        for t in range(0, 2100, 300):
            self.tick(t)
        self.assertEqual(self.notify.call_count, 3)

    def test_retention(self):
        for i in range(100):
            self.tick(i)
        history = json.loads(self.db.get_kv("monitor"))["history"]
        self.assertEqual((len(history), history[0]["at"], history[-1]["seconds"]), (96, 4, 2.5))
