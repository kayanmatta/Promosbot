import unittest
from datetime import datetime, timezone

from tests import helpers  # noqa: F401
from collectors import ShopeeFeedCollector, _awin_rejection, _shopee_rejection
from config import Settings
from main import discount_breakdown
from models import Product

GOOD = {"title": "Mouse Gamer Sem Fio", "price": "50", "sale_price": "40", "item_rating": "4.9",
        "product_link": "https://shopee.com.br/p/1", "global_category1": "Gaming & Consoles", "itemid": "1"}


def shopee(**changes):
    row = {**GOOD, **changes}
    return _shopee_rejection(row, ["mouse gamer"], 4.8, ["Gaming & Consoles"], ["cabo"])


class ShopeeRejectionTests(unittest.TestCase):
    def test_passing_row_has_no_reason(self):
        self.assertIsNone(shopee())

    def test_each_reason_is_reported(self):
        self.assertEqual(shopee(price=""), "sem preço")
        self.assertEqual(shopee(item_rating=""), "sem nota (SHOPEE_MIN_RATING exige nota)")
        self.assertEqual(shopee(item_rating="4.5"), "nota abaixo de SHOPEE_MIN_RATING")
        self.assertEqual(shopee(title="Mouse Gamer Sem Fio cabo USB"), "palavra de SHOPEE_EXCLUDE")
        self.assertEqual(shopee(title="Teclado Gamer"), "fora de SEARCH_QUERIES")
        self.assertEqual(shopee(global_category1="Beauty"), "categoria fora de SHOPEE_CATEGORIES")
        self.assertEqual(shopee(product_link=""), "sem título ou link")

    def test_collector_counts_drops_by_reason(self):
        raw = (
            "\ufeffprice,sale_price,item_rating,title,product_link,global_category1,itemid,product_short link\n"
            "50,40,4.9,Mouse Gamer Sem Fio,https://shopee.com.br/p/1,Gaming & Consoles,1,https://shope.ee/a\n"
            "50,40,4.1,Mouse Gamer Barato,https://shopee.com.br/p/2,Gaming & Consoles,2,https://shope.ee/b\n"
            "50,40,4.9,Cadeira Gamer,https://shopee.com.br/p/3,Gaming & Consoles,3,https://shope.ee/c\n"
        ).encode("utf-8")
        collector = ShopeeFeedCollector("https://feed", ["mouse gamer"], min_rating=4.8,
                                        categories=["Gaming & Consoles"], fetch=lambda url: raw, clock=lambda: 0)
        products = collector.collect()
        self.assertEqual([p.external_id for p in products], ["1"])
        self.assertEqual(collector.drops["nota abaixo de SHOPEE_MIN_RATING"], 1)
        self.assertEqual(collector.drops["fora de SEARCH_QUERIES"], 1)
        self.assertEqual(collector.rows_read, 3)


class AwinRejectionTests(unittest.TestCase):
    def test_reasons(self):
        ok = {"product_name": "Air Fryer", "search_price": "299", "currency": "BRL", "in_stock": "1",
              "aw_deep_link": "https://aw/1", "merchant_deep_link": "https://loja/1"}
        queries = ["air fryer"]
        self.assertIsNone(_awin_rejection(ok, queries))
        self.assertEqual(_awin_rejection({**ok, "in_stock": "0"}, queries), "sem estoque")
        self.assertEqual(_awin_rejection({**ok, "currency": "USD"}, queries), "moeda diferente de BRL")
        self.assertEqual(_awin_rejection({**ok, "search_price": ""}, queries), "sem preço válido")
        self.assertEqual(_awin_rejection({**ok, "product_name": "Panela"}, queries), "fora de SEARCH_QUERIES")


class DiscountBreakdownTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(min_discount_pct=20, max_discount_pct=80)
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def product(self, price, original):
        return Product("shopee", str(price), "Produto", "https://shopee.com.br/1", price, original, fetched_at=self.now)

    def test_counts_each_outcome(self):
        products = [
            self.product(80, 100),   # 20% -> ok
            self.product(90, 100),   # 10% -> abaixo
            self.product(10, 100),   # 90% -> acima
            self.product(50, None),  # sem preço original
        ]
        counts = discount_breakdown(products, self.settings)
        self.assertEqual(counts["ok"], 1)
        self.assertEqual(sum(counts.values()), 4)
        self.assertTrue(any("abaixo" in k for k in counts))
        self.assertTrue(any("acima" in k for k in counts))
        self.assertTrue(any("sem preço original" in k for k in counts))


if __name__ == "__main__":
    unittest.main()
