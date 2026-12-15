import unittest
from datetime import timedelta

from discount_quality import assess, Thresholds
from tests.test_identity import item
from tests.test_cycle import NOW
from storage import SeenStore


class Discounts(unittest.TestCase):
    def evaluate(self, current, original, past=(100,) * 7, other=None, limits=Thresholds()):
        p = item(gtin="4006381333931")
        p.fetched_at = NOW
        with SeenStore(":memory:") as db:
            link = db.resolve_listing(p)
            for i, value in enumerate(past, 1):
                p.price = value
                db.record_price(p, NOW - timedelta(days=i))
                if other:
                    b = item("b", **p.identity)
                    b.price = other
                    db.record_price(b, NOW - timedelta(days=i))
            p.price, p.original_price = current, original
            history = db.history(canonical_id=link.canonical_id, before=NOW, days=7)
            return assess(p, history, limits)

    def test_favorable(self):
        result = self.evaluate(75, 100)
        self.assertEqual((result.status, result.confidence), ("evidencia_favoravel", "alta"))
        self.assertEqual(result.historical_pct, 25)

    def test_inflated(self):
        result = self.evaluate(99, 200)
        self.assertEqual(result.status, "possivel_desconto_artificial")
        self.assertEqual(set(result.reasons), {"inflated", "near"})

    def test_spike(self):
        result = self.evaluate(100, 130, (130, 100, 100, 100, 100))
        self.assertIn("spike", result.reasons)

    def test_incomplete(self):
        result = self.evaluate(50, 200, ())
        self.assertEqual(result.status, "historico_insuficiente")
        self.assertIsNone(result.historical_pct)

    def test_inconsistent(self):
        self.assertEqual(self.evaluate(80, 50).status, "dados_inconsistentes")
        self.assertIn("sources", self.evaluate(80, 100, other=160).reasons)

    def test_no_claim(self):
        result = self.evaluate(105, None)
        self.assertIsNone(result.advertised_pct)
        self.assertEqual(result.status, "desconto_comum")
        self.assertIn("above", result.reasons)

    def test_old_spike_is_not_recent(self):
        self.assertEqual(self.evaluate(98, 110, (100, 100, 150, 100, 100)).status, "desconto_comum")

    def test_configurable(self):
        self.assertEqual(self.evaluate(85, 100, limits=Thresholds(favorable=20)).status, "desconto_comum")
        with self.assertRaises(ValueError):
            Thresholds(near=30)
