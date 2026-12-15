import unittest
from dataclasses import replace

from collection_budget import Policy
from collectors import CollectorError, ShopeeFeedCollector
from product_quality import evaluate, identification, reviews
from shopee_discovery import Routes
from shopee_profile import preview_title
from tests.test_cycle import offer, settings
from tests.test_shopee_discovery import HEADER, row


class AuditTests(unittest.TestCase):
    def source(self, rows, cap=2, scan=100):
        raw = ("\n".join([HEADER, *rows])+"\n").encode()
        c = ShopeeFeedCollector("https://feed.invalid", [], min_rating=4.5, fetch=lambda _: raw)
        c.routes = Routes(settings(shopee_scan_rows=scan), "achadinhos")
        c.policy = Policy(products=cap)
        return c

    def test_order_and_rejected_budget(self):
        rows = [row(i, "Organizador", "1") for i in range(6)]
        rows += [row(i, "Organizador") for i in (9, 8, 7)]
        rows.append(row(10, "Organizador modular doméstico"))
        for sample in (rows, list(reversed(rows))):
            c = self.source(sample)
            self.assertEqual([p.external_id for p in c.collect()], ["10", "7"])
            self.assertEqual(c.rows_read, 10)
            self.assertEqual(len(c.rejections), 6)
            self.assertEqual(c.last_stats["fora_do_corte"], 2)

    def test_limit_before_publication(self):
        with self.assertRaises(CollectorError):
            self.source([row(i, "Organizador") for i in range(3)], scan=2).collect()

    def test_title(self):
        for text in ("Fone ULT‑667 Bluetooth 5.0", "Fone ULT - 667", "Modelo ULT–667"):
            self.assertIn("ULT-667", identification(replace(offer(1), title=text))[1])
            self.assertNotEqual(preview_title(text), "(oculto)")
        for text in ("token: 1234", "https://example.org", "nome@example.org", "11987654321"):
            self.assertEqual(preview_title(text), "(oculto)")

    def test_applicability(self):
        simple = evaluate(replace(offer(1), title="Organizador doméstico"), settings())
        disk = evaluate(replace(offer(2), title="SSD novo"), settings())
        for key in ("interface", "capacity", "model"):
            self.assertNotIn(key, simple.unknown)
            self.assertIn(key, disk.unknown)
        self.assertEqual(simple.dimensions["identification"], 0)
        self.assertIsNone(simple.proven)

    def test_average_is_not_volume(self):
        p = replace(offer(1), rating=5)
        q = evaluate(p, settings())
        self.assertIn("rating_average", q.positive)
        self.assertEqual(q.apparent, "insuficiente")
        self.assertIn("sem volume", reviews(p))
        self.assertEqual(q.dimensions["reviews"], 0)
        self.assertGreater(evaluate(replace(p, rating_count=50), settings()).dimensions["reviews"], 0)
