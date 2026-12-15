import gzip
import unittest
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

from collectors import ShopeeFeedCollector
from pricing import calculate
from ranking import confidence, observation_kind
from storage import SeenStore
from tests.test_cycle import NOW, settings
from tests.test_ranking import history
from tests.test_shopee_and_ranking import feed
from tests.test_telegram_lab import item


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.cfg = settings(shopee_feed_url="https://feed.invalid", feed_max_age_minutes=60)
        self.product = item(fetched_at=NOW)

    def test_neutral_repeat(self):
        repeated = replace(self.product, cached=True)
        self.assertEqual(observation_kind(repeated, self.cfg, NOW), "feed_repetido_valido")
        def trust(p):
            return confidence(p, history(0), calculate(p, NOW), "unknown", "insuficiente", self.cfg, NOW)
        self.assertIn("direta", trust(repeated).unknown)
        self.assertLess(trust(repeated).total, trust(self.product).total)
        self.assertNotIn("direta", trust(self.product).used)
        self.assertIn("amostra", trust(repeated).unknown)

    def test_expired_failure_and_direct(self):
        after = NOW + timedelta(minutes=61)
        self.assertEqual(observation_kind(self.product, self.cfg, after), "desatualizada")
        self.assertEqual(observation_kind(replace(self.product, refresh_failed=True),
                                          self.cfg, NOW), "falha_atualizacao")
        self.assertEqual(observation_kind(replace(self.product, source="mercadolivre"),
                                          self.cfg, NOW), "direta")

    def test_restart(self):
        with SeenStore(":memory:") as store:
            def run():
                c = ShopeeFeedCollector("https://feed.invalid", [], fetch=lambda url: feed())
                c.checkpoint = store
                return c.collect()[0]
            first, second = run(), run()
            self.assertEqual(first.fetched_at, second.fetched_at)
            self.assertTrue(second.cached)

    def test_repacked_csv_not_new_history(self):
        fetch = Mock(side_effect=[gzip.compress(feed(), mtime=1), gzip.compress(feed(), mtime=2),
                                  OSError(), feed().replace(b"54.9", b"55.5")])
        c = ShopeeFeedCollector("https://feed.invalid", [], refresh_minutes=0, fetch=fetch)
        first, repeated, failed, updated = [c.collect()[0] for _ in range(4)]
        self.assertEqual(first.fetched_at, repeated.fetched_at)
        self.assertTrue(repeated.cached)
        self.assertTrue(failed.refresh_failed)
        self.assertFalse(updated.cached)
        with SeenStore(":memory:") as store:
            store.record_prices([first, repeated, failed])
            self.assertEqual(store.conn.execute("SELECT count(*) FROM observations").fetchone()[0], 1)
