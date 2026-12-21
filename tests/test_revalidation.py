import unittest
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

from affiliate import AffiliateLinkBuilder, Link
from commercial import Availability
from main import collect_products, run_cycle
from notifiers import SendResult
from revalidation import review
from storage import SeenStore
from tests.test_commercial import deal
from tests.test_cycle import NOW, TEMPLATE, FakeChannel, offer, settings
from tests.test_pricing import terms


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)
        self.tg = FakeChannel("tg", "html")
        self.builder = AffiliateLinkBuilder(TEMPLATE)

    def cycle(self, products, now=NOW, **kwargs):
        return run_cycle(settings(disclosure_text="Afiliado"), [self.tg], self.builder, self.db,
                         products, [], now=now, sleep=lambda _: None, **kwargs)[0]

    def test_expiry_during_preparation(self):
        end = NOW + timedelta(seconds=1)
        clock = Mock(side_effect=[NOW, end])
        report = self.cycle([deal(expires=end.isoformat())], clock=clock)
        self.assertEqual(report.reviews['invalid'], 1)
        self.assertEqual(self.tg.sent, [])
        self.assertEqual(self.db.conn.execute("SELECT attempts FROM delivery_queue").fetchone(), (0,))

    def test_updated_retry(self):
        self.tg.fail = True
        self.cycle([offer(1)])
        self.tg.fail = False
        later = NOW + timedelta(minutes=5)
        report = self.cycle([offer(1, 60, at=later)], later)
        self.assertEqual(report.reviews["updated"], 1)
        self.assertIn("60,00", self.tg.sent[-1])

    def test_expired_coupon_retry(self):
        self.tg.fail = True
        self.cycle([deal(expires=(NOW + timedelta(minutes=1)).isoformat())])
        report = self.cycle([], NOW + timedelta(minutes=5))
        self.assertEqual(report.reviews["invalid"], 1)
        self.assertEqual(self.db.conn.execute("SELECT state,attempts FROM delivery_queue").fetchone(), ("RETRY", 1))

    def test_outage_then_recovery(self):
        self.tg.fail = True
        self.cycle([offer(1)])
        collector = Mock(source="mercadolivre")
        collector.collect.side_effect = OSError()
        failed = set()
        products, _ = collect_products([collector], failures=failed)
        later = NOW + timedelta(minutes=5)
        self.tg.fail = False
        report = self.cycle(products, later, failed_sources=failed)
        self.assertEqual(report.reviews["temporary_failure"], 1)
        self.assertEqual(len(self.tg.sent), 1)
        self.cycle([offer(1, at=later)], later)
        self.assertEqual(len(self.tg.sent), 2)

    def test_unknown_untouched(self):
        self.tg.send = Mock(return_value=SendResult(False, uncertain=True))
        self.cycle([deal()])
        later = NOW + timedelta(minutes=5)
        self.cycle([replace(offer(1, at=later), availability=Availability("removed", "fixture"))], later)
        self.cycle([offer(1, at=later)], later)
        self.assertEqual(self.db.conn.execute("SELECT state,attempts FROM delivery_queue").fetchone(), ("UNKNOWN", 1))
        self.tg.send.assert_called_once()

    def test_conditions_and_escaping(self):
        p = replace(deal(code="A&B", first_purchase=True, minimum="40", cap="9"),
                    terms=terms(shipping="8", pix="39", cashback="5", installment_total="60"))
        self.cycle([p])
        for text in ("A&amp;B", "se elegível", "primeira compra", "50,00", "mínimo",
                     "PIX", "39,00", "Total parcelado", "60,00", "Cashback", "Frete", "Afiliado"):
            self.assertIn(text, self.tg.sent[0])

        self.assertNotIn("45,00", self.tg.sent[0])

    def test_plain_pix(self):
        self.tg.kind = "plain"
        self.cycle([replace(deal(payment="pix", stackable=True), terms=terms(pix="40"))])
        self.assertIn("36,00", self.tg.sent[0])
        self.assertIn("pagamento PIX", self.tg.sent[0])
        self.assertIn("Frete a consultar", self.tg.sent[0])

    def test_unverified_and_cache_failure(self):
        self.cycle([deal(verified_at=None)])
        self.cycle([replace(offer(2), cached=True, refresh_failed=True)])
        self.assertFalse(self.tg.sent)

    def test_included_coupon_cannot_enter_history(self):
        self.cycle([replace(deal(), terms=terms(included_coupon=True))])
        self.assertFalse(self.tg.sent)
        for table in ("price_history", "observations"):
            self.assertEqual(self.db.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_rounding_on_channel(self):
        self.cycle([replace(deal(percent="50"), price=12.125, original_price=20)])
        self.assertIn("12,13", self.tg.sent[0])
        self.assertIn("6,06", self.tg.sent[0])

    def test_partial_source_only_fresh_item(self):
        self.tg.fail = True
        self.cycle([offer(1)])
        self.tg.fail = False
        later = NOW + timedelta(minutes=6)
        self.cycle([offer(2, at=later)], later, failed_sources={"mercadolivre"})
        self.assertEqual(len(self.tg.sent), 2)
        self.assertIn("Oferta 2", self.tg.sent[-1])
        self.assertEqual(self.db.load_backlog()[0].external_id, "1")

    def test_offer_expires_between_destinations(self):
        second = FakeChannel("wa")
        p = replace(offer(1), availability=Availability(
            "available", "fixture", expires=(NOW + timedelta(seconds=1)).isoformat()))
        clock = Mock(side_effect=[NOW, NOW, NOW, NOW + timedelta(seconds=2)])
        run_cycle(settings(), [self.tg, second], self.builder, self.db, [p], [], now=NOW,
                  sleep=lambda _: None, clock=clock)
        self.assertEqual(len(self.tg.sent) + len(second.sent), 1)

    def test_unsupported_and_link(self):
        p = offer(1)
        status = review(p, settings(), self.builder.build(p), NOW)
        self.assertEqual(status.direct_lookup, "unsupported")
        self.assertEqual(review(p, settings(), Link("https://bad.invalid", True), NOW).status, "invalid")
        self.assertFalse(review(p, settings(), self.builder.build(p), NOW - timedelta(seconds=1)).allowed)
