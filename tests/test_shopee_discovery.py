import unittest
from unittest.mock import Mock

from collectors import ShopeeFeedCollector
from config import Settings
from main import _eligible
from shopee_discovery import Routes
from storage import SeenStore
from tests.test_cycle import settings
from finds import DEFAULT
from datetime import datetime, timezone

HEADER = "itemid,title,price,sale_price,item_rating,global_category1,global_category2,global_catid1,global_catid2,product_link,product_short_link"


def row(key, title, rating="5", sale=""):
    return f"{key},{title},50,{sale},{rating},Casa,Organização,10,20,https://shopee.com.br/p/{key},https://shope.ee/test{key}"


class DiscoveryTests(unittest.TestCase):
    def collect(self, rows, mode="hibrido", **options):
        cfg = settings(**dict({"search_queries": ["ssd"], "shopee_categories": ["Hardware"]}, **options))
        fetch = Mock(return_value=("\n".join([HEADER, *rows])+"\n").encode())
        source = ShopeeFeedCollector("https://feed.invalid", cfg.search_queries, min_rating=cfg.shopee_min_rating,
                                     fetch=fetch)
        source.routes = Routes(cfg, mode)
        products = source.collect()
        fetch.assert_called_once()
        return products, source.routes.funnel

    def test_no_discount_outside_promo(self):
        products, funnel = self.collect([row(1, "Organizador de cozinha")])
        self.assertEqual(products[0].enrichment["routes"], ["achadinhos"])
        self.assertFalse(products[0].has_discount)
        self.assertEqual(funnel["promocoes"]["fora da consulta"], 1)

    def test_global(self):
        products, funnel = self.collect([row(1, "Organizador perigoso"), row(2, "Organizador", "1")],
                                        search_queries=["organizador"], shopee_categories=[], exclude_words=["perigoso"])
        self.assertFalse(products)
        for counts in funnel.values():
            self.assertEqual(counts["exclusão global"], 1)
            self.assertEqual(counts["nota abaixo de SHOPEE_MIN_RATING"], 1)

    def test_independent_exclusions(self):
        products, _ = self.collect([row(1, "Organizador grande"), row(2, "Organizador vermelho")],
                                   search_queries=["organizador"], shopee_categories=["10"],
                                   shopee_promo_exclude=["grande"], shopee_find_exclude=["vermelho"])
        self.assertEqual([p.enrichment["routes"] for p in products], [["achadinhos"], ["promocoes"]])

    def test_id_and_subcategory(self):
        products, _ = self.collect([row(1, "Organizador azul"), row(2, "Organizador verde")],
                                   shopee_find_categories=["10"], shopee_find_subcategories=["20"],
                                   shopee_find_queries=["azul"])
        self.assertEqual([p.external_id for p in products], ["1"])
        self.assertFalse(self.collect([row(1, "Organizador azul")], shopee_find_subcategories=["99"])[0])

    def test_shared_download_and_latest(self):
        products, _ = self.collect([row(1, "Organizador", sale=30), row(1, "Organizador", sale=40)],
                                   search_queries=["organizador"], shopee_categories=["Casa"])
        self.assertEqual(len(products), 1)
        self.assertEqual(products[0].price, 40)
        self.assertEqual(products[0].enrichment["routes"], ["promocoes", "achadinhos"])

    def test_no_cross_strategy_fallback(self):
        products, _ = self.collect([row(1, "Organizador doméstico", sale=25)])
        with SeenStore(":memory:") as store:
            thematic, extra = [], []
            promo = _eligible({p.dedupe_key:p for p in products}, store, ["test"], settings(),
                              datetime.now(timezone.utc), theme=DEFAULT, finds=thematic, opportunities=extra)
            self.assertFalse(promo or extra)
            self.assertEqual(len(thematic), 1)

    def test_shadow_reserves_promotion_budget(self):
        from collection_budget import Policy
        raw = "\n".join([HEADER, row(1, "Organizador"), row(2, "SSD rápido", sale=25)]).encode()
        source = ShopeeFeedCollector("https://feed.invalid", ["ssd"], fetch=lambda url: raw)
        source.routes = Routes(settings(shopee_categories=[]), "hibrido", shadow=True)
        source.policy = Policy(products=1)
        self.assertEqual([p.external_id for p in source.collect()], ["2"])

    def test_settings(self):
        cfg = Settings.from_env({"SHOPEE_FIND_CATEGORIES":"Casa,20"}, dotenv=None)
        self.assertEqual(cfg.shopee_find_categories, ["Casa", "20"])
        self.assertEqual(cfg.finds_mode, "disabled")
        self.assertFalse(self.collect([row(1, "Organizador doméstico")], "promocoes")[0])
