import unittest
from dataclasses import replace
from datetime import timedelta

from benchmark_ranking import simulate
from main import pending_candidates
from storage import SeenStore
from tests.test_cycle import NOW, offer, settings


class BatchSelectionTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)

    def test_query_count(self):
        statements = []
        self.db.conn.set_trace_callback(statements.append)
        result = pending_candidates([offer(i) for i in range(501)], [], self.db, ["a", "b"], settings(), NOW)
        self.assertEqual(len(result), 501)
        self.assertEqual(len(statements), 6)

    def test_legacy_channels(self):
        p = offer(1)
        self.db.mark_sent(p, "*", NOW)
        self.db.mark_sent(offer(1, 90), "telegram:x", NOW-timedelta(days=10))
        names = ["telegram:x", "telegram:y", "b"]
        expected = [n for n in names if self.db.needs_delivery(p, n, now=NOW)]
        self.assertEqual(expected, ["telegram:x"])
        self.assertEqual(pending_candidates([p], [], self.db, names, settings(), NOW)[0][1], expected)

    def test_retry_scope(self):
        p = replace(offer(1), retry_channels=("telegram",))
        result = pending_candidates([], [p], self.db, ["telegram:x", "b"], settings(), NOW)
        self.assertEqual(result[0][1], ["telegram:x"])

    def test_history_cutoff(self):
        p = offer(1, 50)
        for day in range(6):
            self.db.record_price(offer(1, 10 if day == 0 else 100), NOW-timedelta(days=day))
        result = pending_candidates([p], [], self.db, ["test"], settings(price_history_min_points=6), NOW)
        self.assertIsNone(result[0][0].price_context)
        result = pending_candidates([p], [], self.db, ["test"], settings(price_history_min_points=5), NOW)
        self.assertIn("50%", result[0][0].price_context)

    def test_no_history_query(self):
        statements = []
        self.db.conn.set_trace_callback(statements.append)
        pending_candidates([offer(1)], [], self.db, ["a"], settings(price_history_filter=False), NOW)
        self.assertEqual(len(statements), 1)

    def test_simulation(self):
        legacy, smart, scores = simulate()
        self.assertLess(legacy.index("artificial"), legacy.index("favoravel"))
        self.assertLess(smart.index("favoravel"), smart.index("artificial"))
        self.assertLess(smart.index("desconhecido"), smart.index("popular"))
        self.assertNotIn("loja_b", smart)
        self.assertNotIn("vencida", legacy + smart)
        self.assertLess(scores["incerta"][1], scores["condicional"][1])
