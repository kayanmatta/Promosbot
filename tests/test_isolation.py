import sqlite3
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from tests import helpers  # noqa: F401
from affiliate import AffiliateLinkBuilder
from collectors import GenericJsonCollector, MercadoLivreCollector
from main import collect_products, discount_breakdown
from models import Product
from storage import SeenStore
from tests.test_cycle import FakeChannel, TEMPLATE, offer, run, settings


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)
        self.channel = FakeChannel("a")

    def test_normalization_and_source_failure(self):
        broken = Mock(source="bad")
        broken.collect.side_effect = RuntimeError("private-detail")
        data = {"results": [None, {"price": 10 ** 400}, {"id": "3", "title": "ok", "price": 2,
                                                         "permalink": "https://www.mercadolivre.com.br/p/test"}]}
        ml = MercadoLivreCollector(["q"], fetch=lambda *_: data)
        generic = GenericJsonCollector("shop", "fake", [], fetch=lambda _: [
            {"price": 10 ** 400}, {"title": "ok", "price": 2, "url": "https://example.invalid"}
        ])
        with self.assertLogs(level="WARNING") as logs:
            products, errors = collect_products([broken, ml, generic])
        self.assertEqual([p.source for p in products], ["mercadolivre", "shop"])
        self.assertEqual(len(errors), 1)
        self.assertNotIn("private-detail", str(logs.output + errors))

    def test_invalid_products_do_not_reach_storage(self):
        bad = [None, replace(offer(1), category=[]), offer(2, price=float("inf")),
               replace(offer(3), rating="oops"), replace(offer(4), fetched_at=None)]
        products = bad + [offer(5)]
        self.assertEqual(sum(discount_breakdown(products, settings()).values()), len(products))
        with self.assertLogs("promos", "WARNING"):
            report, _ = run(settings(), [self.channel], self.db, products)
        self.assertEqual(report.posted, 1)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0], 1)

    def test_rank_error_keeps_other_candidates(self):
        def score(product):
            if product.external_id == "1":
                raise ArithmeticError("private-detail")
            return 10
        with patch.object(Product, "score", property(score)), self.assertLogs("promos") as logs:
            report, _ = run(settings(), [self.channel], self.db, [offer(1), offer(2)])
        self.assertEqual(report.posted, 1)
        self.assertIn("ranking", str(logs.output))
        self.assertNotIn("private-detail", str(logs.output))

    def test_affiliate_error_does_not_abort_batch(self):
        builder = Mock()
        builder.build.side_effect = [ValueError("private-detail"), AffiliateLinkBuilder(TEMPLATE).build(offer(2))]
        with self.assertLogs("promos") as logs:
            report, _ = run(settings(), [self.channel], self.db, [offer(1), offer(2)], builder=builder)
        self.assertEqual(report.posted, 1)
        self.assertIn("Oferta 2", self.channel.sent[0])
        self.assertNotIn("private-detail", str(logs.output))

    def test_format_failure_leaves_destination_pending_without_attempt(self):
        html = FakeChannel("b", "html")
        channels = [html, self.channel]
        with patch("main.format_html", side_effect=RuntimeError("private-detail")), self.assertLogs("promos"):
            run(settings(), channels, self.db, [offer(1)])
        rows = self.db.conn.execute("SELECT channel,state,attempts FROM delivery_queue ORDER BY channel")
        self.assertEqual(rows.fetchall(), [("a", "SENT", 1), ("b", "PENDING", 0)])
        run(settings(), channels, self.db, [])
        self.assertEqual((len(html.sent), len(self.channel.sent)), (1, 1))

    def test_unexpected_failure_after_send_is_unknown_and_others_continue(self):
        bad = FakeChannel("b")
        bad.send = Mock(side_effect=RuntimeError("private-detail"))
        with self.assertLogs("promos") as logs:
            report, _ = run(settings(), [bad, self.channel], self.db, [offer(1), offer(2)])
        self.assertEqual((report.uncertain_sends, report.posted), (2, 2))
        self.assertNotIn("private-detail", str(logs.output))
        run(settings(), [bad, self.channel], self.db, [offer(1), offer(2)])
        self.assertEqual(bad.send.call_count, 2)
        self.assertEqual(len(self.channel.sent), 2)

    def test_persistence_failure_propagates(self):
        with patch.object(self.db, "_write_sent", side_effect=sqlite3.DatabaseError("fault")):
            with self.assertRaises(sqlite3.DatabaseError):
                run(settings(), [self.channel], self.db, [offer(1), offer(2)])
        self.assertEqual(len(self.channel.sent), 1)
        rows = self.db.conn.execute("SELECT state FROM delivery_queue ORDER BY id")
        self.assertEqual(rows.fetchall(), [("PROCESSING",), ("PENDING",)])

    def test_source_storage_failure_propagates(self):
        auth = Mock()
        auth.header.side_effect = sqlite3.OperationalError("fault")
        with self.assertRaises(sqlite3.OperationalError):
            collect_products([MercadoLivreCollector(["q"], auth=auth)])
