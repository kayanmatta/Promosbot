import unittest
from datetime import datetime, timezone

from tests import helpers  # noqa: F401
from collectors import excluded_word, parse_sold, _product_from_item
from config import Settings
from main import pending_candidates
from models import Product
from storage import SeenStore

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def prod(title, price=80, original=100, sold=None, source="mercadolivre", rating=None, ext=None):
    return Product(source, ext or title, title, "https://www.mercadolivre.com.br/" + title[:8].replace(" ", ""), price, original,
                   fetched_at=NOW, sold_count=sold, rating=rating)


def settings(**kw):
    base = dict(min_discount_pct=20, max_discount_pct=80, exclude_words=["capinha", "capa", "película"])
    base.update(kw)
    return Settings(**base)


class CurrencyTests(unittest.TestCase):
    def test_reject_foreign_price_before_normalization(self):
        from collectors import KabumCollector, _shopee_product

        row = dict(title="Teste", price=50, original_price=100, url="https://shopee.com.br/test")
        for key in ("currency_id", "currency_code", "currency"):
            data = {**row, key: "USD"}
            self.assertIsNone(_product_from_item("shop", data, "id", "title", "url", "price",
                                                 "original_price", "image"))
            self.assertIsNone(_shopee_product(dict(data, product_link=row["url"]), [], 0))
            attrs = dict(row, external_url="https://kabum.com.br/test", offer=data)
            self.assertIsNone(KabumCollector()._to_product({"attributes": attrs}))


class ExclusionTests(unittest.TestCase):
    def test_plural_is_excluded(self):
        self.assertEqual(excluded_word("Kit 3 Capinhas Silicone Celular", ["capinha"]), "capinha")

    def test_substring_is_not_excluded(self):
        self.assertIsNone(excluded_word("Capacidade 128GB", ["capa"]))

    def test_exclusion_applies_to_marketplace_products(self):
        store = SeenStore(":memory:")
        products = [prod("Capinha Silicone Celular Samsung A15", ext="1"),
                    prod("Fone Bluetooth Sony WH-1000XM5", ext="2")]
        cands = pending_candidates(products, [], store, ["telegram"], settings(), NOW)
        titles = [p.title for p, _ in cands]
        self.assertEqual(titles, ["Fone Bluetooth Sony WH-1000XM5"])


class SalesTests(unittest.TestCase):
    def test_parse_sold_accepts_exact_numbers(self):
        self.assertEqual(parse_sold(1200), 1200)
        self.assertEqual(parse_sold("350"), 350)

    def test_parse_sold_ignores_ranges_and_garbage(self):
        self.assertIsNone(parse_sold("RANGO_26_50"))
        self.assertIsNone(parse_sold(None))
        self.assertIsNone(parse_sold(True))

    def test_ml_item_carries_sold_count(self):
        item = {"id": "MLB1", "title": "Fone", "permalink": "https://x", "price": 50,
                "original_price": 100, "sold_quantity": 800}
        p = _product_from_item("mercadolivre", item, "id", "title", "permalink", "price",
                               "original_price", "thumbnail")
        self.assertEqual(p.sold_count, 800)

    def test_min_sold_drops_low_sellers(self):
        store = SeenStore(":memory:")
        products = [prod("Fone A", sold=5, ext="a"), prod("Fone B", sold=500, ext="b")]
        cands = pending_candidates(products, [], store, ["telegram"], settings(min_sold=100), NOW)
        self.assertEqual([p.title for p, _ in cands], ["Fone B"])

    def test_require_sales_data_drops_unknown(self):
        store = SeenStore(":memory:")
        products = [prod("Fone sem dado", sold=None, ext="a"), prod("Fone com dado", sold=10, ext="b")]
        cands = pending_candidates(products, [], store, ["telegram"],
                                   settings(require_sales_data=True), NOW)
        self.assertEqual([p.title for p, _ in cands], ["Fone com dado"])

    def test_sort_by_vendas_puts_most_sold_first_even_with_less_discount(self):
        store = SeenStore(":memory:")
        products = [
            prod("Alto desconto pouca venda", price=50, original=100, sold=10, ext="a"),   # 50%
            prod("Menos desconto muita venda", price=80, original=100, sold=5000, ext="b"),  # 20%
        ]
        cands = pending_candidates(products, [], store, ["telegram"], settings(sort_by="vendas"), NOW)
        self.assertEqual(cands[0][0].title, "Menos desconto muita venda")

    def test_score_without_sales_is_unchanged(self):
        self.assertAlmostEqual(prod("X", price=80, original=100).score, 20.0, places=5)


class ConfigTests(unittest.TestCase):
    def test_exclude_words_falls_back_to_shopee_exclude(self):
        s = Settings.from_env(environ={"SHOPEE_EXCLUDE": "capa,cabo"}, dotenv=None)
        self.assertEqual(s.exclude_words, ["capa", "cabo"])

    def test_exclude_words_overrides_shopee_exclude(self):
        s = Settings.from_env(environ={"SHOPEE_EXCLUDE": "capa", "EXCLUDE_WORDS": "capinha"}, dotenv=None)
        self.assertEqual(s.exclude_words, ["capinha"])

    def test_invalid_sort_by_is_an_error(self):
        self.assertTrue(any("SORT_BY" in e for e in settings(sort_by="clique").validate(dry_run=True)))


if __name__ == "__main__":
    unittest.main()
