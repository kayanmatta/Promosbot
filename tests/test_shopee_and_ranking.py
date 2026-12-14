import unittest
from datetime import datetime, timezone

from tests import helpers  # noqa: F401
from affiliate import AffiliateLinkBuilder
from collectors import CollectorError, ShopeeFeedCollector
from config import Settings
from main import run_cycle
from models import Product
from notifiers import SendResult
from storage import SeenStore
from formatter import format_plain

# Cabeçalho idêntico ao do feed real (com BOM e a coluna "product_short link" com espaço).
HEADER = ("image_link,itemid,price,global_category1,description,global_category2,global_item_attributes,"
          "item_rating,sale_price,global_catid2,discount_percentage,image_link_3,title,global_catid1,"
          "product_link,product_short link")
ROWS = [
    # bem avaliado, com preço de venda menor -> passa
    "https://img/1.jpg,111,54.9,Beauty,desc,,,4.9,49.9,1,9,,Óleo de Cabelo Mel Natural 1kg,2,https://shopee.com.br/p/111,https://shope.ee/an_redir?x=111",
    # nota baixa -> cai pelo mínimo
    "https://img/2.jpg,222,100,Beauty,desc,,,3.9,58.5,1,40,,Óleo de Cabelo Barato,2,https://shopee.com.br/p/222,https://shope.ee/an_redir?x=222",
    # sem preço de venda menor -> preço normal, sem desconto
    "https://img/3.jpg,333,30,Home,desc,,,5,30,1,0,,Mouse Gamer Sem Fio,3,https://shopee.com.br/p/333,https://shope.ee/an_redir?x=333",
    # fora da busca -> não passa
    "https://img/4.jpg,444,20,Home,desc,,,5,15,1,25,,Capinha de celular,3,https://shopee.com.br/p/444,https://shope.ee/an_redir?x=444",
]


def feed(rows=ROWS, header=HEADER):
    return ("\ufeff" + header + "\n" + "\n".join(rows) + "\n").encode("utf-8")


def collector(raw, **kw):
    kw.setdefault("min_rating", 4.8)
    return ShopeeFeedCollector("https://feed", ["oleo", "mouse gamer"], fetch=lambda url: raw, **kw)


class ShopeeFeedTests(unittest.TestCase):
    def test_maps_fields_and_keeps_only_good_matches(self):
        products = collector(feed()).collect()
        self.assertEqual([p.external_id for p in products], ["111", "333"])
        oleo = products[0]
        self.assertEqual(oleo.price, 49.9)            # preço de venda
        self.assertEqual(oleo.original_price, 54.9)   # preço cheio
        self.assertEqual(oleo.rating, 4.9)
        self.assertEqual(oleo.category, "Beauty")
        self.assertEqual(oleo.image_url, "https://img/1.jpg")

    def test_affiliate_link_from_product_short_link_is_tracked(self):
        product = collector(feed()).collect()[0]
        self.assertEqual(product.affiliate_url, "https://shope.ee/an_redir?x=111")
        link = AffiliateLinkBuilder().build(product)
        self.assertTrue(link.tracked)

    def test_no_discount_when_sale_price_not_lower(self):
        mouse = collector(feed(), min_rating=0).collect()
        mouse = [p for p in mouse if p.external_id == "333"][0]
        self.assertIsNone(mouse.original_price)
        self.assertFalse(mouse.has_discount)

    def test_min_rating_zero_keeps_low_rated(self):
        ids = [p.external_id for p in collector(feed(), min_rating=0).collect()]
        self.assertIn("222", ids)

    def test_cache_and_fallback(self):
        state = {"fail": False}
        now = [0.0]
        def fetch(url):
            if state["fail"]:
                raise OSError("sem rede")
            return feed()
        c = ShopeeFeedCollector("https://feed", ["oleo", "mouse gamer"], min_rating=4.8,
                                refresh_minutes=1440, fetch=fetch, clock=lambda: now[0])
        self.assertEqual(len(c.collect()), 2)
        state["fail"] = True
        now[0] = 1440 * 60 + 1  # venceu o cache: tenta de novo, falha, usa o anterior
        self.assertEqual(len(c.collect()), 2)

    def test_failure_without_cache_raises(self):
        def fetch(url):
            raise OSError("x")
        with self.assertRaises(CollectorError):
            ShopeeFeedCollector("https://feed", [], fetch=fetch).collect()

    def test_gzip_feed(self):
        import gzip
        self.assertEqual(len(collector(gzip.compress(feed())).collect()), 2)


class RankingTests(unittest.TestCase):
    def test_score_prefers_rating_at_same_discount(self):
        a = Product("shopee", "a", "A", "https://a", 50, 100, rating=5.0)
        b = Product("shopee", "b", "B", "https://b", 50, 100, rating=4.5)
        self.assertGreater(a.score, b.score)

    def test_low_rating_lowers_score(self):
        good = Product("shopee", "g", "G", "https://g", 50, 100, rating=4.8)
        bad = Product("shopee", "b", "B", "https://b", 50, 100, rating=4.0)
        self.assertGreater(good.score, bad.score)

    def test_formatter_shows_rating(self):
        p = Product("shopee", "x", "Produto", "https://x", 50, 100, rating=4.9)
        self.assertIn("4.9", format_plain(p, "https://l"))


class CategoryCapTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_category_cap_moves_extra_to_backlog(self):
        class Fake:
            name = "telegram"; kind = "plain"
            def __init__(self):
                self.sent = []
            def send(self, text, image_url=None):
                self.sent.append(text)
                return SendResult(True)
        now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        products = [
            Product("shopee", str(i), f"Produto {i} oleo", f"https://shopee.com.br/{i}", 50 - i, 100,
                    affiliate_url=f"https://shope.ee/{i}", category="Beauty", fetched_at=now)
            for i in range(4)
        ]
        s = Settings.from_env({}, dotenv=None)
        s.max_posts_per_cycle = 10
        s.max_per_category_per_cycle = 2
        s.send_interval_seconds = 0
        s.require_affiliate = True
        ch = Fake()
        from affiliate import AffiliateLinkBuilder as B
        report, backlog = run_cycle(s, [ch], B(), self.store, products, [], now=now, sleep=lambda _: None)
        self.assertEqual(len(ch.sent), 2)
        self.assertEqual(len(backlog), 2)


class ShopeeConfigTests(unittest.TestCase):
    def test_feed_must_be_https(self):
        s = Settings.from_env({"SHOPEE_FEED_URL": "http://x"}, dotenv=None)
        self.assertTrue(any("https://" in e for e in s.validate(dry_run=True)))

    def test_defaults(self):
        s = Settings.from_env({}, dotenv=None)
        self.assertEqual(s.shopee_min_rating, 4.5)
        self.assertEqual(s.shopee_refresh_minutes, 1440)
        self.assertEqual(s.max_per_category_per_cycle, 2)
        self.assertEqual(s.feed_max_age_minutes, 2880)
        self.assertTrue(s.price_history_filter)
        for allowed in ("cabo", "display", "suporte"):
            self.assertNotIn(allowed, s.shopee_exclude)


if __name__ == "__main__":
    unittest.main()


class CouponTests(unittest.TestCase):
    def test_coupon_shown_when_present(self):
        from formatter import format_html
        p = Product("kabum", "1", "Produto", "https://x", 100, 200, coupon="PROMO10", coupon_note="acima de R$ 150")
        self.assertIn("PROMO10", format_html(p, "https://l"))
        self.assertIn("acima de R$ 150", format_plain(p, "https://l"))

    def test_no_coupon_line_without_code(self):
        from formatter import format_html
        p = Product("shopee", "1", "Produto", "https://x", 100, 200)
        self.assertNotIn("cupom", format_html(p, "https://l"))


class ShopeeFilterTests(unittest.TestCase):
    def test_category_filter_drops_other_categories(self):
        raw = feed([
            "https://img/1.jpg,111,50,Mobile & Gadgets,d,,,4.9,40,1,20,,Fone Bluetooth X,2,https://shopee.com.br/p/111,https://shope.ee/x1",
            "https://img/2.jpg,222,50,Beauty,d,,,4.9,40,1,20,,Fone Bluetooth Y,2,https://shopee.com.br/p/222,https://shope.ee/x2",
        ])
        c = ShopeeFeedCollector("https://feed", ["fone bluetooth"], min_rating=4.8,
                                categories=["Mobile & Gadgets"], fetch=lambda u: raw)
        self.assertEqual([p.external_id for p in c.collect()], ["111"])

    def test_exclude_words_drop_accessories(self):
        raw = feed([
            "https://img/1.jpg,111,50,Mobile & Gadgets,d,,,4.9,40,1,20,,Fone Bluetooth X,2,https://shopee.com.br/p/111,https://shope.ee/x1",
            "https://img/2.jpg,222,50,Mobile & Gadgets,d,,,4.9,40,1,20,,Capinha para Fone Bluetooth,2,https://shopee.com.br/p/222,https://shope.ee/x2",
        ])
        c = ShopeeFeedCollector("https://feed", ["fone bluetooth"], min_rating=4.8,
                                exclude=["capinha"], fetch=lambda u: raw)
        self.assertEqual([p.external_id for p in c.collect()], ["111"])


class WordMatchTests(unittest.TestCase):
    def test_capa_does_not_match_capacidade(self):
        from collectors import _contains_word
        self.assertFalse(_contains_word("Fone com capacidade de bateria 40h", "capa"))
        self.assertTrue(_contains_word("Capa para iPhone 13", "capa"))
        self.assertTrue(_contains_word("Película de vidro", "película"))
        self.assertTrue(_contains_word("Kit reposição filtro", "kit reposição"))
