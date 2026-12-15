import unittest
from datetime import datetime, timezone
from pathlib import Path

from tests import helpers  # noqa: F401
from affiliate import AffiliateLinkBuilder
from config import ROOT, Settings
from main import build_channels, run_cycle
from models import Product
from notifiers import SendResult
from storage import SeenStore
from tests.test_cycle import FakeChannel, offer, settings as cycle_settings

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


class DisclosureTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_no_affiliate_disclosure_on_untracked_link(self):
        ch = FakeChannel("telegram", "html")
        s = cycle_settings(require_affiliate=False, disclosure_text="Links de afiliado: X")
        run_cycle(s, [ch], self.store and AffiliateLinkBuilder(), self.store, [offer(1)], [], now=NOW,
                  sleep=lambda _: None)
        self.assertNotIn("Links de afiliado", ch.sent[0])

    def test_disclosure_on_tracked_link(self):
        ch = FakeChannel("telegram", "html")
        s = cycle_settings(disclosure_text="Links de afiliado: X")
        run_cycle(s, [ch], AffiliateLinkBuilder({"mercadolivre": "https://meli.la/?u={url}"}), self.store,
                  [offer(1)], [], now=NOW, sleep=lambda _: None)
        self.assertIn("Links de afiliado: X", ch.sent[0])

    def test_awin_product_is_tracked_without_template(self):
        ch = FakeChannel("telegram", "html")
        p = Product("kabum", "1", "Produto", "https://www.kabum.com.br/1", 50, 100, affiliate_url="https://www.awin1.com/1", fetched_at=NOW)
        s = cycle_settings(disclosure_text="Links de afiliado: X")
        run_cycle(s, [ch], AffiliateLinkBuilder(), self.store, [p], [], now=NOW, sleep=lambda _: None)
        self.assertIn("https://www.awin1.com/1", ch.sent[0])
        self.assertIn("Links de afiliado: X", ch.sent[0])


class ConfigTests(unittest.TestCase):
    def test_awin_feeds_from_env(self):
        s = Settings.from_env({"AWIN_FEED_KABUM": "https://feed/k?x=1&y=2", "AWIN_FEED_SHOPEE": ""}, dotenv=None)
        self.assertEqual(s.awin_feeds, {"kabum": "https://feed/k?x=1&y=2"})

    def test_awin_feed_must_be_https(self):
        s = Settings.from_env({"AWIN_FEED_KABUM": "http://feed"}, dotenv=None)
        self.assertTrue(any("https://" in e for e in s.validate(dry_run=True)))

    def test_discount_bounds(self):
        s = Settings.from_env({"MIN_DISCOUNT_PCT": "80", "MAX_DISCOUNT_PCT": "70"}, dotenv=None)
        self.assertTrue(s.validate(dry_run=True))

    def test_default_max_discount(self):
        self.assertEqual(Settings.from_env({}, dotenv=None).max_discount_pct, 80.0)

    def test_affiliate_warning_when_not_required(self):
        s = Settings.from_env({"REQUIRE_AFFILIATE": "false"}, dotenv=None)
        self.assertTrue(any("REQUIRE_AFFILIATE" in w for w in s.warnings()))

    def test_env_example_is_valid_and_has_no_stray_query(self):
        example = ROOT / ".env.example"
        s = Settings.from_env({}, dotenv=example)
        self.assertEqual(s.validate(dry_run=True), [])
        for query in s.search_queries:
            self.assertNotIn("(", query, f"consulta suspeita no .env.example: {query!r}")

    def test_baileys_dry_run_creates_no_worker(self):
        s = Settings.from_env({"WHATSAPP_ENABLED": "true", "WHATSAPP_MODE": "baileys",
                               "WHATSAPP_TARGETS": "1@g.us"}, dotenv=None)
        channels, worker = build_channels(s, dry_run=True)
        self.assertIsNone(worker)
        self.assertEqual([c.name for c in channels], ["telegram", "whatsapp:1@g.us"])

    def test_baileys_real_run_creates_one_shared_worker(self):
        s = Settings.from_env({"WHATSAPP_ENABLED": "true", "WHATSAPP_MODE": "baileys",
                               "WHATSAPP_TARGETS": "1@g.us,2@g.us"}, dotenv=None)
        channels, worker = build_channels(s, dry_run=False)
        self.assertIsNotNone(worker)
        self.assertIs(channels[0].worker, channels[1].worker)


if __name__ == "__main__":
    unittest.main()
