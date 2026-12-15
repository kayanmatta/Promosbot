import unittest

from tests import helpers  # noqa: F401
from families import classify_family
from models import Product
from shopee_evidence import enrich


class FamilyTests(unittest.TestCase):
    def test_audio_group(self):
        for title in ("Fone Bluetooth XT11", "Fone Y39", "Fone 5s Pro", "Fone KZ ZSN PRO 2",
                      "JBL Tune 520BT", "Earbuds", "Headset gamer"):
            with self.subTest(title=title):
                result = classify_family(title)
                self.assertEqual(result.group, "personal_audio")
                self.assertTrue(result.evidence)
                self.assertEqual(result.role, "main")

    def test_product_names(self):
        for title, expected in [
            ("Smartwatch S20 PRO Max", "smartwatch"), ("Mouse Logitech", "mouse"),
            ("Luminária para monitor", "monitor_light"), ("Monitor light bar", "monitor_light"),
            ("Organizador doméstico", "organizer"), ("Caixa organizadora", "organizer"),
            ("Controle para Xbox", "gamepad"), ("Cortina blackout", "curtain"),
            ("Cordless drill", "drill"), ("Air fryer", "air_fryer"),
            ("Geladeira", "fridge"), ("Pet feeder", "pet_feeder"),
            ("Cama para cães", "pet_bed"), ("ARRANHADOR", "scratcher"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(classify_family(title).family, expected)

    def test_variant_independent(self):
        for title, ambiguous in (("SSD genérico 120 GB a 480 GB", True), ("SSD Kingston 480GB", False)):
            product = Product("shopee", "1", title, "https://shopee.com.br/p/1", 150,
                              category="Informática", enrichment=enrich({"title": title}))
            self.assertEqual(product.commercial_family.family, "ssd")
            self.assertEqual("price_variant" in product.enrichment["ambiguous"], ambiguous)
            self.assertEqual(product.category_key, "computing")
            self.assertEqual(product.identity, {})
            self.assertEqual(product.dedupe_key, "shopee:1")

    def test_accessories_and_parts(self):
        for title in ("Case para SSD Kingston", "Capa para JBL Tune 520BT", "Mouse pad Logitech",
                      "Pulseira compatível com smartwatch", "Acessório para fone Y39"):
            self.assertEqual(classify_family(title).role, "accessory")
        for title in ("Almofadas de reposição para fone", "Replacement ear pads JBL Tune 520BT",
                      "Bateria para smartwatch"):
            self.assertEqual(classify_family(title).role, "part")

    def test_abstain(self):
        for title in ("Mouse + teclado", "Kit para SSD", "Fone com estojo", "Logitech", "",
                      "JBL", "Microfone", "Compatível com Smartwatch", "Kit SSD e mouse"):
            self.assertEqual(classify_family(title, "Hardware").family, "unknown", title)
