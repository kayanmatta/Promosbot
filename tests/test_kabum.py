import unittest

from tests import helpers  # noqa: F401
from collectors import KabumCollector
from config import Settings


def item(**attrs):
    base = {"title": "Mouse Gamer", "price": 200.0, "offer": {"price_with_discount": 150.0},
            "product_link": "mouse", "available": True}
    base.update(attrs)
    return {"id": 123, "attributes": base}


class KabumParsingTests(unittest.TestCase):
    def test_price_photo_and_coupon(self):
        product = KabumCollector([])._to_product(
            item(photos={"p": ["https://img/x.jpg"]}, stamps={"title": "CUPOM X"})
        )
        self.assertEqual(product.price, 150.0)
        self.assertEqual(product.original_price, 200.0)
        self.assertEqual(product.image_url, "https://img/x.jpg")
        self.assertEqual(product.url, "https://www.kabum.com.br/produto/123/mouse")
        self.assertEqual(product.note, "Cupom: CUPOM X")

    def test_no_invented_pix_label(self):
        product = KabumCollector([])._to_product(item())
        self.assertIsNone(product.note)  # antes havia "Preço no Pix" sem confirmação

    def test_unavailable_skipped(self):
        self.assertIsNone(KabumCollector([])._to_product(item(available=False)))


class KabumPacingTests(unittest.TestCase):
    def test_pause_between_requests(self):
        sleeps = []
        def fetch(url, **kw):
            return {"data": [item()]}
        collector = KabumCollector(["hardware", "perifericos"], pause=3.0, fetch=fetch, sleep=sleeps.append)
        collector.collect()
        # 2 categorias x 2 páginas = 4 requisições, 3 pausas
        self.assertEqual(sleeps, [3.0, 3.0, 3.0])


class KabumConfigTests(unittest.TestCase):
    def test_unofficial_api_off_by_default(self):
        s = Settings.from_env({}, dotenv=None)
        self.assertFalse(s.kabum_unofficial)
        self.assertEqual(s.warnings(), [
            "REQUIRE_AFFILIATE=false: ofertas sem link de afiliado serão publicadas (sem o aviso de afiliado)"
        ] if not s.require_affiliate else [])

    def test_unofficial_api_warns_when_enabled(self):
        s = Settings.from_env({"KABUM_UNOFFICIAL_API": "true"}, dotenv=None)
        self.assertTrue(any("não oficial" in w for w in s.warnings()))


if __name__ == "__main__":
    unittest.main()
