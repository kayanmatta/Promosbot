import unittest
from datetime import datetime, timedelta, timezone

from tests import helpers  # noqa: F401
from models import Product
from storage import SeenStore

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def prod(price=100.0):
    return Product("mercadolivre", "42", "Air fryer", "https://x.com/42", price, 200.0)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_new_product_needs_delivery(self):
        self.assertTrue(self.store.needs_delivery(prod(), "telegram", now=NOW))

    def test_sent_channel_not_resent_within_cooldown(self):
        self.store.mark_sent(prod(), "telegram", NOW)
        self.assertFalse(self.store.needs_delivery(prod(), "telegram", now=NOW + timedelta(days=1), cooldown_days=7))

    def test_channels_are_independent(self):
        # Falha no WhatsApp não pode reenviar pro Telegram
        self.store.mark_sent(prod(), "telegram", NOW)
        self.assertTrue(self.store.needs_delivery(prod(), "whatsapp:120@g.us", now=NOW))

    def test_repost_after_cooldown_only_if_price_dropped(self):
        self.store.mark_sent(prod(100.0), "telegram", NOW)
        later = NOW + timedelta(days=8)
        self.assertFalse(self.store.needs_delivery(prod(95.0), "telegram", now=later, cooldown_days=7, drop_pct=10))
        self.assertTrue(self.store.needs_delivery(prod(85.0), "telegram", now=later, cooldown_days=7, drop_pct=10))

    def test_legacy_rows_cover_all_channels(self):
        self.store.conn.execute("CREATE TABLE posted (dedupe_key TEXT PRIMARY KEY, source TEXT, url TEXT, title TEXT, price REAL, posted_at TEXT)")
        self.store.conn.execute(
            "INSERT INTO posted VALUES ('mercadolivre:42','mercadolivre','https://x.com/42','Air fryer',100,?)",
            (NOW.isoformat(),),
        )
        self.store.conn.execute("PRAGMA user_version = 0")
        self.store._migrate()
        self.assertFalse(self.store.needs_delivery(prod(), "whatsapp:x", now=NOW + timedelta(days=1)))

    def test_prune(self):
        self.store.record_price(prod(), NOW - timedelta(days=200))
        self.store.record_price(prod(), NOW)
        self.assertEqual(self.store.prune_price_history(keep_days=90, now=NOW), 1)

    def test_context_manager(self):
        with SeenStore(":memory:") as store:
            self.assertTrue(store.needs_delivery(prod(), "telegram", now=NOW))

    def test_record_price_skips_unchanged_within_24h(self):
        self.assertTrue(self.store.record_price(prod(100.0), NOW))
        self.assertFalse(self.store.record_price(prod(100.0), NOW + timedelta(minutes=15)))
        self.assertTrue(self.store.record_price(prod(90.0), NOW + timedelta(minutes=30)))
        self.assertTrue(self.store.record_price(prod(90.0), NOW + timedelta(hours=25)))
        count = self.store.conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
        self.assertEqual(count, 3)

    def test_price_median_requires_min_points_and_window(self):
        p = prod(200.0)
        for day in range(4):
            self.store.record_price(p, NOW - timedelta(days=day + 1))
        self.assertIsNone(self.store.price_median(p.dedupe_key, window_days=30, min_points=5, now=NOW))
        self.store.record_price(p, NOW - timedelta(days=5))
        self.assertAlmostEqual(
            self.store.price_median(p.dedupe_key, window_days=30, min_points=5, now=NOW),
            200.0,
        )
        # Pontos fora da janela de 3 dias não contam
        self.assertIsNone(self.store.price_median(p.dedupe_key, window_days=3, min_points=5, now=NOW))

    def test_backlog_persists_across_reopen(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "promos.db")
            item = Product(
                "shopee", "99", "Fone", "https://shopee.com.br/p/99", 80.0, 160.0,
                affiliate_url="https://shope.ee/99", rating=4.9, category="Audio",
                coupon="SOM10", coupon_note="acima de R$ 50", fetched_at=NOW,
            )
            with SeenStore(db) as s1:
                s1.save_backlog([item], now=NOW)
            with SeenStore(db) as s2:
                loaded = s2.load_backlog()
                self.assertEqual(len(loaded), 1)
                self.assertEqual(loaded[0].dedupe_key, item.dedupe_key)
                self.assertEqual(loaded[0].coupon, "SOM10")
                self.assertEqual(loaded[0].fetched_at, NOW)
                s2.save_backlog([], now=NOW)
                self.assertEqual(s2.load_backlog(), [])


if __name__ == "__main__":
    unittest.main()
