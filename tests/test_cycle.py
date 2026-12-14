import unittest
from datetime import datetime, timedelta, timezone

from tests import helpers  # noqa: F401
from affiliate import AffiliateLinkBuilder
from config import Settings
from main import InstanceLock, format_collect_stats, pending_candidates, run_cycle
from models import Product
from notifiers import SendResult
from storage import SeenStore

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
TEMPLATE = {"mercadolivre": "https://go.example/?u={url}"}


class FakeChannel:
    def __init__(self, name, kind="plain", fail=False):
        self.name = name
        self.kind = kind
        self.fail = fail
        self.sent = []

    def send(self, text, image_url=None):
        self.sent.append(text)
        if self.fail:
            return SendResult(False, "fora do ar")
        return SendResult(True)


def offer(i, price=50.0, original=100.0, at=NOW):
    return Product("mercadolivre", str(i), f"Oferta {i}", f"https://ml/{i}", price, original, fetched_at=at)


def settings(**overrides):
    s = Settings.from_env({}, dotenv=None)
    s.send_interval_seconds = 0
    s.require_affiliate = True
    for k, v in overrides.items():
        setattr(s, k, v)
    return s


def run(s, channels, store, products, backlog=None, builder=None):
    return run_cycle(
        s, channels, builder or AffiliateLinkBuilder(TEMPLATE), store, products,
        backlog or [], now=NOW, sleep=lambda _: None,
    )


class CycleTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_telegram_failure_does_not_resend_whatsapp(self):
        tg = FakeChannel("telegram", "html", fail=True)
        wa = FakeChannel("whatsapp:g@g.us")
        channels = [tg, wa]
        products = [offer(1)]
        run(settings(), channels, self.store, products)
        self.assertEqual(len(wa.sent), 1)
        tg.fail = False
        report, _ = run(settings(), channels, self.store, products)
        self.assertEqual(len(wa.sent), 1)  # não repostou no WhatsApp
        self.assertEqual(len(tg.sent), 2)  # Telegram tentou de novo e deu certo
        self.assertEqual(report.posted, 1)

    def test_same_offer_twice_in_one_cycle_posted_once(self):
        tg = FakeChannel("telegram", "html")
        run(settings(), [tg], self.store, [offer(1), offer(1)])
        self.assertEqual(len(tg.sent), 1)

    def test_limit_moves_rest_to_backlog_then_posts_next_cycle(self):
        tg = FakeChannel("telegram", "html")
        s = settings(max_posts_per_cycle=2)
        products = [offer(i, price=50 + i) for i in range(1, 5)]
        _, backlog = run(s, [tg], self.store, products)
        self.assertEqual(len(tg.sent), 2)
        self.assertEqual(len(backlog), 2)
        run(s, [tg], self.store, [], backlog=backlog)
        self.assertEqual(len(tg.sent), 4)

    def test_untracked_offers_skipped_when_affiliate_required(self):
        tg = FakeChannel("telegram", "html")
        report, _ = run(settings(require_affiliate=True), [tg], self.store, [offer(1)],
                        builder=AffiliateLinkBuilder())
        self.assertEqual(tg.sent, [])
        self.assertEqual(report.untracked_skipped, 1)

    def test_untracked_allowed_when_not_required(self):
        tg = FakeChannel("telegram", "html")
        run(settings(require_affiliate=False), [tg], self.store, [offer(1)], builder=AffiliateLinkBuilder())
        self.assertEqual(len(tg.sent), 1)

    def test_below_min_discount_ignored(self):
        tg = FakeChannel("telegram", "html")
        run(settings(min_discount_pct=60), [tg], self.store, [offer(1)])  # 50% < 60%
        self.assertEqual(tg.sent, [])

    def test_absurd_discount_ignored(self):
        tg = FakeChannel("telegram", "html")
        run(settings(), [tg], self.store, [offer(1, price=1, original=1000)])  # 99.9%
        self.assertEqual(tg.sent, [])

    def test_stale_backlog_dropped(self):
        tg = FakeChannel("telegram", "html")
        old = offer(9, at=NOW - timedelta(hours=5))
        run(settings(backlog_max_age_minutes=60), [tg], self.store, [], backlog=[old])
        self.assertEqual(tg.sent, [])

    def test_price_drop_after_cooldown_reposts(self):
        tg = FakeChannel("telegram", "html")
        s = settings(repost_cooldown_days=7, repost_price_drop_pct=10)
        run(s, [tg], self.store, [offer(1, price=50)])
        later = NOW + timedelta(days=8)
        run_cycle(s, [tg], AffiliateLinkBuilder(TEMPLATE), self.store,
                  [offer(1, price=40, at=later)], [], now=later, sleep=lambda _: None)
        self.assertEqual(len(tg.sent), 2)

    def test_send_is_html_for_telegram_and_plain_for_whatsapp(self):
        tg = FakeChannel("telegram", "html")
        wa = FakeChannel("whatsapp:x@g.us", "plain")
        run(settings(), [tg, wa], self.store, [offer(1)])
        self.assertIn("<b>", tg.sent[0])
        self.assertNotIn("<b>", wa.sent[0])

    def test_candidates_pending_dedupe_prefers_fresher(self):
        older = offer(1, price=40, at=NOW - timedelta(minutes=10))
        newer = offer(1, price=45, at=NOW)
        cands = pending_candidates([older, newer], [], self.store, ["telegram"], settings(), NOW)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0][0].price, 45)

    def test_feed_max_age_keeps_cached_feed_within_limit(self):
        s = settings(shopee_feed_url="https://feed", backlog_max_age_minutes=60, feed_max_age_minutes=1440)
        fresh_feed = Product(
            "shopee", "1", "Fone", "https://s/1", 50, 100,
            affiliate_url="https://aff/1", fetched_at=NOW - timedelta(hours=12),
        )
        stale_feed = Product(
            "shopee", "2", "Mouse", "https://s/2", 50, 100,
            affiliate_url="https://aff/2", fetched_at=NOW - timedelta(hours=30),
        )
        cands = pending_candidates([fresh_feed, stale_feed], [], self.store, ["telegram"], s, NOW)
        self.assertEqual([p.external_id for p, _ in cands], ["1"])

    def test_price_history_filter_blocks_fake_discount_and_explains_real_drop(self):
        s = settings(price_history_filter=True, price_history_drop_pct=10,
                     price_history_window_days=30, price_history_min_points=5)
        for day in range(5):
            self.store.record_price(offer(1, price=200.0, original=300.0), NOW - timedelta(days=day + 1))

        tg = FakeChannel("telegram", "html")
        # Desconto de vitrine (original=400, atual=195 -> só 2.5% abaixo da mediana de 200): barrado
        run(s, [tg], self.store, [offer(1, price=195.0, original=400.0)])
        self.assertEqual(tg.sent, [])

        # Queda real (150 -> 25% abaixo da mediana de 200): passa com contexto
        run(s, [tg], self.store, [offer(1, price=150.0, original=300.0)])
        self.assertEqual(len(tg.sent), 1)
        self.assertIn("25% abaixo da mediana de 30 dias", tg.sent[0])

    def test_instance_lock_prevents_concurrent_acquire(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "promos.db.lock"
            first = InstanceLock(lock_path)
            second = InstanceLock(lock_path)
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            first.release()
            self.assertTrue(second.acquire())
            second.release()

    def test_format_collect_stats(self):
        class FakeCollector:
            source = "shopee"
            last_stats = {"lidas": 100, "aceitos": 3, "excluido:capa": 12, "excluido:pelicula": 5}

        lines = format_collect_stats([FakeCollector()])
        self.assertEqual(len(lines), 1)
        self.assertIn("shopee:", lines[0])
        self.assertIn("lidas=100", lines[0])
        self.assertIn("capa(12)", lines[0])


if __name__ == "__main__":
    unittest.main()
