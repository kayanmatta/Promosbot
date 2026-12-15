import unittest
from datetime import timedelta
from unittest.mock import Mock

from affiliate import AffiliateLinkBuilder
from benchmark_finds import simulate
from storage import SeenStore
from tests.test_cycle import NOW, FakeChannel, offer, run, settings
from tests.test_find_collections import lamp


class FindsCycleTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)
        self.ch = FakeChannel("telegram")

    def cycle(self, products, mode="active", **kw):
        return run(settings(finds_mode=mode, **kw), [self.ch], self.db, products)[0]

    def test_default(self):
        self.assertEqual(settings().finds_mode, "disabled")
        self.assertEqual(self.cycle([lamp(1)], "disabled").selected, 0)

    def test_validation(self):
        for kw in (dict(finds_collection='{"theme":null}'), dict(finds_mode="typo")):
            self.assertTrue(any("FINDS_" in e for e in settings(**kw).validate()))

    def test_shadow(self):
        result = self.cycle([lamp(1), offer(2)], "shadow")
        self.assertEqual(result.finds["selected"], 1)
        self.assertEqual((result.selected, result.posted, result.backlog), (1, 1, 0))
        self.assertIn("Oferta 2", self.ch.sent[0])
        self.assertNotIn("mercadolivre", str(result.finds))

    def test_overlap(self):
        result = self.cycle([lamp(1, original_price=80), offer(2)], ranking_mode="intelligent")
        self.assertEqual((result.finds["overlap"], result.posted), (1, 2))
        self.assertEqual(len(self.ch.sent), 2)

    def test_cross_engine_equivalence(self):
        identity = {"gtin":"4006381333931"}
        result = self.cycle([lamp(1, identity=identity), lamp(2, identity=identity, original_price=80)])
        self.assertEqual(result.posted, 1)

    def test_recovery(self):
        self.assertEqual(self.cycle([lamp(1), lamp(2)], max_posts_per_cycle=1).backlog, 1)
        self.assertEqual(self.cycle([]).posted, 1)
        self.assertEqual(self.cycle([lamp(1), lamp(2)]).posted, 0)

    def test_unknown(self):
        self.ch.send = Mock(side_effect=TimeoutError())
        self.assertEqual(self.cycle([lamp(1)]).uncertain_sends, 1)
        self.assertEqual(self.cycle([lamp(1, original_price=80)]).posted, 0)
        self.assertEqual(self.ch.send.call_count, 1)

    def test_filters(self):
        self.assertEqual(self.cycle([lamp(1)], require_sales_data=True).posted, 0)
        self.assertEqual(self.cycle([lamp(1)], exclude_words=["mesa"]).posted, 0)
        self.assertEqual(self.cycle([lamp(1, refresh_failed=True)]).posted, 0)
        result, _ = run(settings(finds_mode="active"), [self.ch], self.db, [lamp(1)],
                        builder=AffiliateLinkBuilder({}))
        self.assertEqual(result.selected, 0)

    def test_no_unsupported_discount(self):
        p = lamp(1, original_price=42)
        self.assertEqual(self.cycle([p]).posted, 1)
        self.assertNotIn("(-", self.ch.sent[0])

    def test_stale(self):
        self.assertEqual(self.cycle([lamp(1, fetched_at=NOW-timedelta(days=45))]).posted, 0)

    def test_scenarios(self):
        promos, rows = simulate()
        self.assertEqual(set(promos), {"caro", "ambos"})
        self.assertEqual({x[0] for x in rows}, {"util", "imagem", "cupom", "a", "ambos"})

    def test_temporary_failure_preserves_retry(self):
        self.ch.fail = True
        self.cycle([lamp(1)])
        self.ch.fail = False
        self.cycle([lamp(1, cached=True, refresh_failed=True)])
        self.assertEqual(len(self.db.load_backlog()), 1)
        later = NOW + timedelta(minutes=10)
        result, _ = run(settings(finds_mode="active"), [self.ch], self.db,
                        [lamp(1, fetched_at=later)], now=later)
        self.assertEqual(result.posted, 1)

    def test_conditional_price(self):
        from tests.test_commercial import promo
        from commercial import Availability
        p = lamp(1, promotion=promo(first_purchase=True), availability=Availability("available", "fixture"))
        self.assertEqual(self.cycle([p]).posted, 1)
        self.assertIn("se elegível", self.ch.sent[0])
        self.assertIn("primeira compra", self.ch.sent[0])

    def test_strict_finds(self):
        result = self.cycle([lamp(1)], availability_policy="strict")
        self.assertEqual(result.posted, 0)
        result = self.cycle([lamp(1)], "shadow")
        self.assertEqual((result.finds["simulated_selected"], result.effective_selected), (1, 0))
