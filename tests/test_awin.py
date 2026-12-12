import gzip
import unittest

from tests import helpers  # noqa: F401
from affiliate import AffiliateLinkBuilder
from collectors import AwinFeedCollector, CollectorError, parse_feed
from utils import HttpError

CSV = (
    "aw_product_id,merchant_product_id,product_name,search_price,rrp_price,currency,in_stock,"
    "aw_deep_link,merchant_deep_link,aw_image_url,merchant_image_url\n"
    '1,SKU1,"Air Fryer Mondial 5L",299.90,499.90,BRL,1,https://www.awin1.com/cread.php?x=1,'
    "https://www.kabum.com.br/produto/1,https://img/1.jpg,\n"
    "2,SKU2,Esgotado,100.00,200.00,BRL,0,https://www.awin1.com/cread.php?x=2,https://kabum/2,,\n"
    "3,SKU3,Dolar,10.00,20.00,USD,1,https://www.awin1.com/cread.php?x=3,https://kabum/3,,\n"
    "4,SKU4,Air Fryer Preço Ruim,80.00,50.00,BRL,1,https://www.awin1.com/cread.php?x=4,https://kabum/4,,\n"
)

XML = b"""<?xml version="1.0"?>
<productlist>
  <product>
    <aw_product_id>9</aw_product_id>
    <product_name>Fone Bluetooth X</product_name>
    <search_price>129.00</search_price>
    <rrp_price>299.00</rrp_price>
    <currency>BRL</currency>
    <in_stock>1</in_stock>
    <aw_deep_link>https://www.awin1.com/cread.php?x=9</aw_deep_link>
    <merchant_deep_link>https://loja/9</merchant_deep_link>
  </product>
</productlist>"""


def fetch_returning(payload):
    def fetch(url):
        return payload
    return fetch


class ParseFeedTests(unittest.TestCase):
    def test_csv(self):
        rows = parse_feed(CSV.encode("utf-8"))
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["product_name"], "Air Fryer Mondial 5L")

    def test_gzip_csv(self):
        rows = parse_feed(gzip.compress(CSV.encode("utf-8")))
        self.assertEqual(len(rows), 4)

    def test_xml(self):
        rows = parse_feed(XML)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["search_price"], "129.00")


class AwinCollectorTests(unittest.TestCase):
    def test_filters_stock_currency_and_bad_original(self):
        c = AwinFeedCollector("kabum", "https://feed", [], fetch=fetch_returning(CSV.encode()))
        products = c.collect()
        self.assertEqual([p.external_id for p in products], ["1", "4"])
        first = products[0]
        self.assertEqual(first.price, 299.9)
        self.assertEqual(first.original_price, 499.9)
        self.assertEqual(first.image_url, "https://img/1.jpg")
        self.assertIsNone(products[1].original_price)  # rrp menor que o preço é descartado

    def test_affiliate_url_is_the_awin_deeplink(self):
        c = AwinFeedCollector("kabum", "https://feed", [], fetch=fetch_returning(CSV.encode()))
        product = c.collect()[0]
        self.assertEqual(product.affiliate_url, "https://www.awin1.com/cread.php?x=1")
        link = AffiliateLinkBuilder().build(product)
        self.assertTrue(link.tracked)
        self.assertEqual(link.url, product.affiliate_url)

    def test_query_filter(self):
        c = AwinFeedCollector("kabum", "https://feed", ["notebook"], fetch=fetch_returning(CSV.encode()))
        self.assertEqual(c.collect(), [])

    def test_xml_feed_collects(self):
        c = AwinFeedCollector("kabum", "https://feed", [], fetch=fetch_returning(XML))
        self.assertEqual(c.collect()[0].price, 129.0)

    def test_cache_avoids_refetch_within_window(self):
        calls = []
        now = [0.0]
        def fetch(url):
            calls.append(url)
            return CSV.encode()
        c = AwinFeedCollector("kabum", "https://feed", [], refresh_minutes=60, fetch=fetch, clock=lambda: now[0])
        c.collect()
        now[0] = 60.0
        c.collect()
        self.assertEqual(len(calls), 1)
        now[0] = 3601.0
        c.collect()
        self.assertEqual(len(calls), 2)

    def test_failure_uses_cache_when_available(self):
        state = {"fail": False}
        now = [0.0]
        def fetch(url):
            if state["fail"]:
                raise HttpError(503)
            return CSV.encode()
        c = AwinFeedCollector("kabum", "https://feed", [], refresh_minutes=1, fetch=fetch, clock=lambda: now[0])
        self.assertEqual(len(c.collect()), 2)
        state["fail"] = True
        now[0] = 500.0
        self.assertEqual(len(c.collect()), 2)

    def test_failure_without_cache_raises(self):
        def fetch(url):
            raise HttpError(503)
        with self.assertRaises(CollectorError):
            AwinFeedCollector("kabum", "https://feed", [], fetch=fetch).collect()


if __name__ == "__main__":
    unittest.main()
