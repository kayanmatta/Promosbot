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


if __name__ == "__main__":
    unittest.main()
