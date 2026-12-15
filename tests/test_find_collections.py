import unittest
from dataclasses import replace

from affiliate import Link
from find_collections import Policy, compose, policy
from finds import Theme
from storage import SeenStore
from tests.test_commercial import promo
from tests.test_cycle import NOW, settings
from tests.test_finds import product


def lamp(i, **kw):
    return product(external_id=str(i), title=f"Luminária de mesa {i}", **kw)


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)

    def collect(self, products, **kw):
        self.db.record_prices(products)
        ready = [(p, [], Link(p.url, False)) for p in products]
        return compose(self.db.conn, ready, Policy(**kw), settings(require_affiliate=False), NOW)

    def test_budget(self):
        data = [lamp(1, price=51), lamp(2)]
        result = self.collect(data, theme=Theme("Até 50", ["luminária"], maximum=50))
        self.assertEqual([x.product.external_id for x in result.items], ["2"])
        self.assertEqual(result.items[0].content.origin, "mercadolivre")

    def test_source(self):
        self.assertFalse(self.collect([lamp(1)], marketplace="outra").items)

    def test_diversity(self):
        rows = [lamp(2), lamp(1), product(title="Organizador dobrável", external_id="3")]
        result = self.collect(rows, per_term=1)
        self.assertEqual([x.product.external_id for x in result.items], ["3", "1"])
        self.assertEqual(len(self.collect(rows, quantity=1).items), 1)

    def test_equivalent(self):
        attrs = {"gtin": "4006381333931"}
        rows = [lamp(1, identity=attrs), lamp(2, identity=attrs, source="outra")]
        self.assertEqual(len(self.collect(rows).items), 1)

    def test_incomplete(self):
        for key in ("min_score", "min_confidence", "min_content"):
            self.assertFalse(self.collect([lamp(1)], **{key:100}).items)

    def test_conditional(self):
        data = [lamp(1, promotion=promo(first_purchase=True))]
        self.assertFalse(self.collect(data).items)
        row = self.collect(data, min_confidence=20).items[0]
        self.assertTrue(row.cost.conditional)
        self.assertIsNone(row.cost.confirmed_total)
        self.assertEqual(row.cost.announced, 40)

    def test_config(self):
        self.assertEqual(policy('{"theme":{"name":"Setup","keywords":["mouse"]}}').theme.name, "Setup")
        for raw in ('{"per_term":0}', '{"quantity":true}', '{"min_score":101}'):
            self.assertRaises(ValueError, policy, raw)

    def test_superseded(self):
        p = lamp(1)
        self.assertFalse(self.collect([p, replace(p, unavailable=True)]).items)
