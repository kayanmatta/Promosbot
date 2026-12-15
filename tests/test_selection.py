import unittest
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock, patch

from storage import SeenStore
from tests.test_cycle import NOW, FakeChannel, offer, run, settings


class ModeTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)
        self.channel = FakeChannel("telegram")

    def cycle(self, mode, items, **kw):
        return run(settings(ranking_mode=mode, **kw), [self.channel], self.db, items)[0]

    def test_default_and_config(self):
        self.assertEqual(settings().ranking_mode, "legacy")
        self.assertTrue(any("RANKING_MODE" in x for x in settings(ranking_mode="x").validate()))

    def test_shadow(self):
        result = self.cycle("shadow", [offer(2), offer(1)], max_posts_per_cycle=1)
        self.assertEqual(result.posted, 1)
        self.assertFalse(result.ranking["same_order"])
        self.assertIn("Oferta 2", self.channel.sent[0])
        self.assertNotIn("mercadolivre", str(result.ranking))

    def test_intelligent_history(self):
        p = offer(2, 60)
        self.db.record_prices(replace(p, fetched_at=NOW-timedelta(days=i+1), price=100) for i in range(15))
        result = self.cycle("intelligent", [offer(1, 30), p], max_posts_per_cycle=1)
        self.assertEqual(result.backlog, 1)
        self.assertIn("Oferta 2", self.channel.sent[0])
        self.assertEqual(self.cycle("intelligent", []).posted, 1)

    def test_equivalent(self):
        items = [replace(offer(i), identity={"gtin":"4006381333931"}) for i in (1, 2)]
        result = self.cycle("intelligent", items)
        self.assertEqual((result.posted, result.backlog), (1, 1))

    def test_unknown(self):
        self.channel.send = Mock(side_effect=TimeoutError())
        for mode in ("intelligent", "shadow", "legacy"):
            self.cycle(mode, [offer(1)])
        self.assertEqual(self.channel.send.call_count, 1)

    def test_failure(self):
        with patch("selection.evaluate", side_effect=ValueError):
            self.assertEqual(self.cycle("intelligent", [offer(1)]).posted, 0)
            self.assertEqual(self.cycle("shadow", []).posted, 1)

    def test_filters(self):
        items = [offer(1, 95), replace(offer(2), unavailable=True), replace(offer(3), currency="USD"),
                 replace(offer(4), affiliate_url="file:///tmp"), replace(offer(5), refresh_failed=True)]
        self.assertEqual(self.cycle("intelligent", items).posted, 0)

    def test_cooldown(self):
        self.db.mark_sent(offer(1), "telegram", NOW)
        self.assertEqual(self.cycle("intelligent", [offer(1)]).posted, 0)

    def opportunity(self, stock=True, days=10, **kwargs):
        from commercial import Availability
        p = replace(offer(9, 60, 65), identity={"gtin":"4006381333931"},
                    availability=Availability("available", "fixture") if stock else None)
        self.db.record_prices(replace(p, price=100, fetched_at=NOW-timedelta(days=i+1))
                              for i in range(days))
        return replace(p, **kwargs)

    def test_low_advertised(self):
        p = self.opportunity()
        self.assertEqual(self.cycle("legacy", [p]).posted, 0)
        shadow = self.cycle("shadow", [p])
        self.assertEqual((shadow.posted, shadow.backlog, shadow.ranking["count"]), (0, 0, 1))
        self.assertEqual(self.cycle("intelligent", [p]).posted, 1)
        self.assertEqual(self.cycle("intelligent", [p]).posted, 0)

    def test_no_history(self):
        self.assertEqual(self.cycle("intelligent", [self.opportunity(days=1)]).posted, 0)

    def test_unknown_stock(self):
        self.assertEqual(self.cycle("intelligent", [self.opportunity(stock=False)]).posted, 0)

    def test_no_identity(self):
        self.assertEqual(self.cycle("intelligent", [self.opportunity(identity={})]).posted, 0)

    def test_inflated_excluded_from_exception(self):
        p = self.opportunity(original_price=150)
        self.assertEqual(self.cycle("intelligent", [p], min_discount_pct=70).posted, 0)

    def test_without_reference(self):
        self.assertEqual(self.cycle("intelligent", [self.opportunity(original_price=None)]).posted, 1)

    def test_strict_policy(self):
        from commercial import Availability
        self.assertEqual(self.cycle("legacy", [offer(1)], availability_policy="strict").posted, 0)
        for i, state in enumerate(("available", "limited"), 2):
            p = replace(offer(i), availability=Availability(state, "fixture"))
            self.assertEqual(self.cycle("legacy", [p], availability_policy="strict").posted, 1)

    def test_strict_validation(self):
        self.assertTrue(any("AVAILABILITY_POLICY" in e for e in settings(availability_policy="typo").validate()))

    def test_shadow_failure_metrics(self):
        self.channel.fail = True
        result = self.cycle("shadow", [offer(1), offer(2)], delivery_attempts_per_cycle=1)
        self.assertEqual(result.ranking["simulated_selected"], 2)
        self.assertEqual((result.effective_selected, result.send_attempts, result.confirmed_publications), (1, 1, 0))

    def test_simulation_never_confirmed(self):
        from notifiers import SendResult
        self.channel.send = Mock(return_value=SendResult(True, dry_run=True))
        report = self.cycle("shadow", [offer(1)])
        self.assertEqual((report.simulated_attempts, report.send_attempts, report.confirmed_publications), (1, 0, 0))

    def test_confirmed_once(self):
        result, _ = run(settings(), [self.channel, FakeChannel("other")], self.db, [offer(1)])
        self.assertEqual((result.effective_selected, result.send_attempts, result.confirmed_publications), (1, 2, 1))
