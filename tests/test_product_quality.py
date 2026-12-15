import unittest
from dataclasses import replace

from product_quality import evaluate
from shopee_evidence import enrich
from tests.test_cycle import offer, settings


class QualityTests(unittest.TestCase):
    def test_price_independent(self):
        p = replace(offer(1), title="Fone Bluetooth XT11", rating=5)
        q = evaluate(p, settings())
        self.assertEqual(q, evaluate(replace(p, original_price=500), settings()))
        self.assertEqual(q.dimensions["reviews"], 0)
        self.assertIn("rating_count", q.unknown)
        self.assertLess(q.score, 50)

    def test_no_brand_preference(self):
        p = replace(offer(1), title="SSD Kingston 480 GB", identity={"brand": "Kingston"})
        q = evaluate(p, settings())
        self.assertIn("authenticity", q.unknown)
        self.assertEqual(q.score, evaluate(replace(p, identity={"brand": "Outra"}), settings()).score)
        self.assertIn("inferred_capacity", q.positive)

    def test_conflict(self):
        p = replace(offer(1), title="SSD 120 GB a 480 GB")
        self.assertIn("price_variant", evaluate(p, settings()).conflicts)

    def test_context(self):
        data = enrich({"global_category2": "Cozinha", "global_catid2": "22",
                       "global_item_attributes": '[{"attr_id":1,"status":1}]'})
        q = evaluate(replace(offer(1), category="Casa", enrichment=data), settings())
        self.assertIn("Cozinha", q.context)
        self.assertIn("family", q.unknown)
        self.assertIn("brand", q.unknown)
        self.assertGreater(q.relevance, 0)

    def test_accessory(self):
        main = evaluate(replace(offer(1), title="Smartwatch S20 PRO Max"), settings())
        accessory = evaluate(replace(offer(1), title="Capa para Smartwatch S20 PRO Max"), settings())
        self.assertLess(accessory.relevance, main.relevance)

    def test_weights(self):
        self.assertIn("QUALITY_WEIGHTS inválido", settings(quality_weights="1,2").validate())
        self.assertEqual(evaluate(offer(1), settings(quality_weights="100,0,0,0,0,0")).score, 0)
