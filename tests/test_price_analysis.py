import unittest
from datetime import timedelta

from tests.test_cycle import NOW, FakeChannel, run, settings, offer
from tests.test_identity import item
from storage import SeenStore


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)
        self.a = item(gtin="4006381333931")
        self.b = item("b", **self.a.identity)
        self.link = self.db.resolve_listing(self.a)

    def add(self, p, price, days, minutes=0):
        p.price = price
        self.db.record_price(p, NOW - timedelta(days=days, minutes=minutes))

    def stats(self, **kw):
        return self.db.history(before=NOW, canonical_id=self.link.canonical_id, **kw)

    def test_balanced(self):
        for m in range(30):
            self.add(self.a, 50, 1, m)
        self.add(self.b, 100, 1)
        self.add(self.b, 105, 2)
        h = self.stats(current=45)
        self.assertEqual((h.count, h.days, h.sources, h.minimum, h.maximum), (32, 2, 2, 50, 105))
        self.assertEqual((h.median, h.mean, h.variation_pct, h.age_days), (90, 90, -50, 2))
        self.assertAlmostEqual(h.coverage, 2 / 30)
        self.assertEqual(self.db.history(before=NOW, listing_id=self.link.id).median, 50)

    def test_windows_and_exclusion(self):
        for d in (0, 7, 30, 90, 180, 181):
            self.add(self.a, d + 1, d)
        for index, d in enumerate((7, 30, 90, 180), 1):
            h = self.stats(days=d)
            self.assertEqual((h.count, h.latest), (index, 8))
            self.assertFalse(h.sufficient)

    def test_empty_and_foreign(self):
        self.a.currency = "USD"
        self.add(self.a, 10, 2)
        self.assertIsNone(self.stats().minimum)
        self.assertIsNone(self.stats(currency="USD").median)

    def test_variant(self):
        self.add(self.a, 50, 1)
        self.b.identity["color"] = "azul"
        self.add(self.b, 70, 2)
        self.assertEqual(self.stats().count, 1)

    def test_cache(self):
        p = offer(1)
        for hours in (0, 25):
            run(settings(), [FakeChannel("tg")], self.db, [p], now=NOW + timedelta(hours=hours))
        self.assertEqual(self.db.conn.execute("SELECT price,reference FROM observations").fetchall(), [(50, 100)])
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM price_history").fetchone()[0], 1)

    def test_retention_and_legacy(self):
        self.db.conn.execute("INSERT INTO price_history VALUES ('a:1',123,?)", (NOW.isoformat(),))
        self.add(self.a, 50, 180)
        self.add(self.a, 70, 182)
        self.db.prune_price_history(now=NOW)
        self.assertEqual(self.db.conn.execute("SELECT price FROM observations").fetchall(), [(50,)])
        self.assertEqual(self.stats(days=180).count, 1)

    def test_missing_reference(self):
        self.a.original_price = None
        self.add(self.a, 50, 1)
        self.assertIsNone(self.db.conn.execute("SELECT reference FROM observations").fetchone()[0])
