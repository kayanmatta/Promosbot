import unittest
from dataclasses import replace
from datetime import timedelta

from commercial import Availability
from comparison import compare
from storage import SeenStore
from tests.test_commercial import promo
from tests.test_cycle import NOW, settings
from tests.test_identity import item
from tests.test_pricing import terms


def sample(source, price, shipping):
    return replace(item(source, gtin="4006381333931"), price=price,
                   terms=terms(shipping=shipping), availability=Availability("available", "fixture"))


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)
        self.a, self.b = sample("a", 40, 20), sample("b", 50, 0)
        self.db.record_prices([self.a, self.b])
        self.key = self.db.resolve_listing(self.a).canonical_id

    def compare(self):
        return compare(self.db, self.key, [self.a, self.b], settings(), NOW)

    def test_different_minima(self):
        result = self.compare()
        self.assertEqual(result.lowest_advertised, ("a:1",))
        self.assertEqual(result.lowest_total, ("b:1",))
        self.assertEqual(result.offers["a:1"].quality.status, "historico_insuficiente")

    def test_tie(self):
        self.b.price = 60
        self.assertEqual(self.compare().lowest_total, ("a:1", "b:1"))

    def test_unknown_shipping(self):
        self.b.terms = terms(pix=30)
        result = self.compare()
        self.assertFalse(result.lowest_total)
        self.assertEqual(result.offers["b:1"].alternatives[0].subtotal, 30)

    def test_conditional(self):
        self.b.promotion = promo(source="b", selected=True)
        result = self.compare()
        self.assertFalse(result.lowest_total)
        self.assertEqual(result.offers["b:1"].cost.conditional_total, 45)

    def test_variant_and_currency(self):
        self.a.identity["capacity"] = "1TB"
        self.db.resolve_listing(self.a)
        self.assertFalse(self.compare().lowest_advertised)
        self.b.currency = "USD"
        self.assertEqual(len(self.compare().excluded), 2)

    def test_stale(self):
        self.a.fetched_at -= timedelta(days=1)
        self.assertFalse(self.compare().lowest_total)

    def test_query_count(self):
        products = [sample("s" + str(i), 40, 1) for i in range(100)]
        self.db.record_prices(products)
        sql = []
        self.db.conn.set_trace_callback(sql.append)
        result = compare(self.db, self.key, products, settings(), NOW)
        self.assertEqual(len(result.offers), 100)
        self.assertEqual(len(sql), 3)

    def test_expired_excluded(self):
        self.a.promotion = promo(source="a", expires=NOW.isoformat())
        self.assertIn("a:1", self.compare().excluded)
        self.assertFalse(self.compare().lowest_total)

    def test_unverified_excluded(self):
        self.a.promotion = promo(source="a", verified_at=None)
        self.assertIn("a:1", self.compare().excluded)

    def test_payment_cost_matches_selection(self):
        from affiliate import Link
        from selection import evaluate
        from unittest.mock import patch
        import ranking
        for mode in ("pix", "installment_total"):
            self.a.terms = terms(shipping=0, **{mode:35})
            self.a.promotion = promo(source="a", payment=mode, stackable=True)
            result = self.compare()
            self.assertFalse(result.lowest_total)
            ready = [(p, [], Link(p.url, False)) for p in (self.a, self.b)]
            with patch("ranking.score", wraps=ranking.score) as score:
                evaluate(self.db.conn, ready, settings(require_affiliate=False), NOW, {})
                call = next(x for x in score.call_args_list if x.args[0] == self.a)
                self.assertEqual(call.args[2], result.offers["a:1"].cost)
                self.assertEqual(call.args[2].payment, mode)
                self.assertIsNone(call.kwargs["comparison"])

    def test_unknown_stock_does_not_compete(self):
        self.a.availability = None
        self.assertFalse(self.compare().lowest_total)
