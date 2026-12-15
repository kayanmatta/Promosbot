import unittest
from dataclasses import replace

from priority import Candidate, prioritize
from tests.test_cycle import NOW, offer, settings


def row(i, **kw):
    return Candidate(replace(offer(i), **kw), 60, 70)


def order(rows, **kw):
    return [r.product.external_id for r in prioritize(rows, settings(**kw), NOW)]


class PriorityTests(unittest.TestCase):
    def test_ties(self):
        self.assertEqual(order([row(2), row(1)]), ["1", "2"])

    def test_limits(self):
        self.assertEqual(order([row(1), row(2)], max_per_category_per_cycle=1), ["1"])
        self.assertEqual(order([row(1), row(2)], max_posts_per_cycle=1), ["1"])

    def test_marketplace(self):
        rows = [row(1), row(2), row(3, source="z")]
        self.assertEqual(order(rows), ["1", "3", "2"])

    def test_category_and_band(self):
        rows = [row(1), row(2), row(3, category_key="phones"), row(4, price=20)]
        self.assertEqual(order(rows, max_per_category_per_cycle=3), ["1", "3", "4", "2"])

    def test_equivalence(self):
        self.assertEqual(order([replace(row(i), canonical="x") for i in (1, 2)]), ["1"])

    def test_watch(self):
        watch = '[{"source":"mercadolivre","id":"2","priority":100}]'
        self.assertEqual(order([row(1), row(2)], watchlist=watch), ["2", "1"])

    def test_recent(self):
        self.assertEqual(order([replace(row(1), recent=1), row(2)]), ["2", "1"])
