import unittest
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock, patch

from commercial import Availability
from notifiers import SendResult
from revalidation import Review
from shopee_evidence import enrich
from storage import SeenStore
from tests.test_cycle import NOW, FakeChannel, offer, run, settings


def identified(i):
    return replace(offer(i), title="SSD Exemplo série rápida 480 GB", category_key="hardware",
                   availability=Availability("available", "fixture"),
                   identity={"brand": "Exemplo", "model": str(i), "capacity": "480GB",
                             "interface": "SATA", "mpn": str(i)})


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)
        self.channel = FakeChannel("teste")
        self.cfg = settings(admission_mode="active", max_posts_per_cycle=5, max_per_category_per_cycle=5)

    def seed(self, p):
        self.db.record_prices(replace(p, price=100, fetched_at=NOW-timedelta(days=i)) for i in range(1, 11))

    def batch(self, *products):
        return run(self.cfg, [self.channel], self.db, list(products))[0]

    def test_zero_without_history(self):
        report = self.batch(replace(offer(1, 25), title="Fone Bluetooth XT11", rating=5),
                            replace(offer(2), title="Smartwatch S20 PRO Max"))
        self.assertEqual(report.admission["REVIEW"], 2)
        self.assertEqual(report.admission["confiança"], 2)
        self.assertEqual(report.admission["historico_insuficiente"], 2)
        self.assertEqual(report.posted, 0)

    def test_two_of_five(self):
        for i in (1, 2):
            self.seed(identified(i))
        report = self.batch(*(identified(i) for i in range(1, 6)))
        self.assertEqual(report.admission["APPROVED"], 2)
        self.assertEqual(report.posted, 2)

    def test_no_discount_find_without_brand(self):
        self.cfg.finds_mode = "active"
        p = replace(offer(1, 30, None), title="Organizador modular de cozinha",
                    category_key="home", image_url="https://example.org/img.jpg",
                    enrichment=enrich({"description": "Divisórias para temperos",
                                       "material": "metal", "size": "20 cm"}))
        report = self.batch(p)
        self.assertEqual(report.finds["admission"]["APPROVED"], 1)
        self.assertEqual(report.posted, 1)

    def test_shared_veto(self):
        self.cfg.finds_mode = "active"
        self.cfg.finds_collection = '{"theme":{"name":"Discos","keywords":["ssd"]}}'
        self.cfg.find_admission = self.cfg.promo_admission = "0,0,0,0"
        p = replace(identified(1), title="SSD modular 120 GB a 480 GB")
        self.seed(p)
        report = self.batch(p)
        self.assertEqual(report.finds["admission"]["REJECTED"], 1)
        self.assertEqual(report.admission["REJECTED"], 1)
        self.assertEqual(report.posted, 0)

    def test_default_and_shadow(self):
        self.assertEqual(settings().admission_mode, "disabled")
        self.cfg.admission_mode = "shadow"
        report = self.batch(offer(1))
        self.assertEqual(report.admission["REVIEW"], 1)
        self.assertEqual(report.posted, 1)

    def test_assessment_failure(self):
        with patch("selection.evaluate", side_effect=ValueError):
            self.assertEqual(self.batch(offer(1)).posted, 0)
            self.cfg.admission_mode = "shadow"
            self.assertEqual(self.batch(offer(2)).posted, 1)

    def test_hybrid_diversity_after_admission(self):
        self.cfg.finds_mode = "active"
        self.cfg.max_posts_per_cycle = 2
        find = replace(offer(20, 30, None), title="Organizador modular de cozinha",
                       category_key="home", image_url="https://example.org/img.jpg",
                       enrichment=enrich({"description": "Divisórias para temperos",
                                          "material": "metal", "size": "20 cm"}))
        similar = replace(identified(1), title="Organizador premium", category_key="home",
                          identity={"brand": "X", "model": "XL", "size": "60 cm", "material": "metal"})
        disk = identified(2)
        self.seed(similar)
        self.seed(disk)
        report = self.batch(find, similar, disk)
        self.assertEqual(report.posted, 2)
        self.assertEqual(report.finds["admission"]["APPROVED"], 2)
        self.assertIn("Organizador modular", self.channel.sent[0])
        self.assertIn("SSD Exemplo", self.channel.sent[1])

    def test_unknown(self):
        p = identified(1)
        self.seed(p)
        self.channel.send = Mock(return_value=SendResult(False, uncertain=True))
        self.batch(p)
        self.batch(p)
        self.channel.send.assert_called_once()
        self.assertEqual(self.db.conn.execute("SELECT state FROM delivery_queue").fetchone()[0], "UNKNOWN")

    def test_final_review(self):
        p = identified(1)
        self.seed(p)
        with patch("main.review", return_value=Review("invalid", "removed")):
            report = self.batch(p)
        self.assertEqual(report.admission["APPROVED"], 1)
        self.assertFalse(self.channel.sent)

    def test_config(self):
        self.assertIn("ADMISSION_MODE inválido", settings(admission_mode="on").validate())
        self.assertIn("PROMO_ADMISSION inválido", settings(promo_admission="nan,0,0,0").validate())
