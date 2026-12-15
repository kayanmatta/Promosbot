import unittest
from datetime import timedelta
from unittest.mock import Mock

from availability import availability
from commercial import Availability
from collectors import AwinFeedCollector
from storage import SeenStore
from tests.test_awin import CSV
from tests.test_cycle import NOW, offer, run, settings, FakeChannel


class StockTests(unittest.TestCase):
    def test_unknown_and_source(self):
        self.assertEqual(availability(offer(1), settings(), NOW), "unknown")
        c = AwinFeedCollector("shop", "fake", [], fetch=Mock(side_effect=[CSV.encode(), OSError()]),
                              clock=Mock(side_effect=[0, 1, 99999]))
        original, cached, fallback = [c.collect()[0] for _ in range(3)]
        self.assertEqual(original.availability.state, "available")
        self.assertFalse(original.cached)
        self.assertTrue(cached.cached)
        self.assertTrue(fallback.refresh_failed)
        self.assertEqual(fallback.fetched_at, original.fetched_at)

    def test_variant_region(self):
        p = offer(1)
        p.availability = Availability("limited", "fixture", variant="X", region="SP")
        self.assertEqual(availability(p, settings(), NOW, "SP"), "inconclusive")
        p.identity = {"mpn": "X"}
        self.assertEqual(availability(p, settings(), NOW), "inconclusive")
        self.assertEqual(availability(p, settings(), NOW, "SP"), "limited")

    def test_expiry(self):
        p = offer(1)
        p.availability = Availability("available", "fixture", expires=NOW.isoformat())
        self.assertEqual(availability(p, settings(), NOW), "stale")

    def test_policy(self):
        s = settings(freshness_minutes='{"mercadolivre":2}')
        self.assertEqual(availability(offer(1), s, NOW + timedelta(minutes=3)), "stale")
        s.freshness_minutes = '{"x":0}'
        self.assertIn("SOURCE_FRESHNESS_MINUTES", str(s.validate(True)))

    def test_suspend_and_recover(self):
        with SeenStore(":memory:") as db:
            tg = FakeChannel("tg", fail=True)
            run(settings(), [tg], db, [offer(1)])
            later = NOW + timedelta(minutes=5)
            p = offer(1, at=later)
            p.availability = Availability("presale", "fixture")
            tg.fail = False
            run(settings(), [tg], db, [p], now=later)
            run(settings(), [tg], db, [], now=later)
            self.assertEqual(len(tg.sent), 1)
            later += timedelta(minutes=1)
            run(settings(), [tg], db, [offer(1, at=later)], now=later)
            self.assertEqual(len(tg.sent), 2)

    def test_removed(self):
        with SeenStore(":memory:") as db:
            tg = FakeChannel("tg", fail=True)
            run(settings(), [tg], db, [offer(1)])
            p = offer(1)
            p.availability = Availability("removed", "fixture")
            run(settings(), [tg], db, [p])
            self.assertEqual(db.load_backlog(), [])
