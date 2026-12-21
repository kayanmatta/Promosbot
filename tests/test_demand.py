import unittest
from dataclasses import replace
from datetime import datetime, timezone, timedelta

from demand import Demand, Observation, counter, daily_velocity, popularity
from discount_quality import assess
from models import Product
from shopee_curation import history_for
from commercial import Terms


class DemandTests(unittest.TestCase):
    def test_precision(self):
        self.assertIsNone(counter(None).exact)
        self.assertIsNone(counter(True).exact)
        self.assertEqual(counter(0).exact, 0)
        self.assertEqual(counter("10 mil").precision, "aproximado")
        self.assertIsNone(counter("10 mil").exact)
        self.assertEqual(counter("10000+").precision, "limite_inferior")
        self.assertEqual(counter("mais de 10 mil vendidos").value, 10000)
        self.assertIsNone(counter("RANGO_26_50").value)

    def test_separate_populations(self):
        sales = counter(10)
        self.assertEqual(popularity("amazon", sales, [10, 20]), 0)
        self.assertEqual(popularity("amazon", sales, [1, 10]), 100)
        self.assertIsNone(popularity("amazon", sales, [10]))
        self.assertEqual(popularity("shopee", sales), popularity("shopee", sales, [1, 10]))
        self.assertIsNone(popularity("shopee", counter("10 mil")))
        self.assertIsNone(popularity("shopee", Demand(rank=1).product_sales))

    def test_interval(self):
        first = Observation("example", "listing", "store", "variant", "initial",
                            datetime.now(timezone.utc), counter(5), True)
        last = replace(first, at=first.at+timedelta(days=2), sales=counter(9))
        self.assertEqual(daily_velocity(first, last), 2)
        self.assertIsNone(daily_velocity(first, None))
        for fields in (dict(at=first.at), dict(cumulative_authorized=False), dict(listing="other"),
                       dict(seller="other"), dict(marketplace="other"), dict(variant="other"),
                       dict(series="reset"), dict(sales=counter("8 mil")), dict(sales=counter("9+")),
                       dict(sales=counter(4)), dict(sales=counter(None))):
            self.assertIsNone(daily_velocity(first, replace(last, **fields)))

    def test_fit3_manual_reference(self):
        # Observação do administrador. Dados de envio são locais e não universais.
        info = dict(origin="manual", catalog="MLB80271897", variant="prata, pulseira branca",
                    condition="novo", store="Samsung", official_reported=True, warranty_months=12,
                    shipping_mode="Full", decision="revisao")
        signals = Demand(product_sales=counter("mais de 10 mil"), rating=4.9, review_count=counter(9007),
                         rank=1, rank_category="Smartbands", seller_sales=counter("mais de 1 milhão"),
                         followers=counter("mais de 769,2 mil"), reputation="MercadoLíder Platinum")
        p = Product("mercadolivre", "MLB3625139089", "Samsung Galaxy Fit3", "", 169, 499,
                    identity=dict(brand="Samsung", model="Galaxy Fit3"), seller="Mercado Livre Eletrônicos",
                    rating=signals.rating, rating_count=signals.review_count.exact, sold_count=signals.product_sales.exact,
                    terms=Terms("manual", pix="152.10", shipping="0", shipping_region="local do administrador"))
        self.assertNotEqual(info["catalog"], p.external_id)
        self.assertEqual((signals.product_sales.value, signals.seller_sales.value, signals.followers.value),
                         (10000, 1000000, 769200))
        self.assertIsNone(p.sold_count)
        self.assertEqual(p.rating_count, 9007)
        self.assertEqual((p.terms.pix, p.price, p.original_price), ("152.10", 169, 499))
        self.assertEqual(assess(p, history_for({}, p.fetched_at, p.price)).status, "historico_insuficiente")
        self.assertFalse(p.affiliate_url)
