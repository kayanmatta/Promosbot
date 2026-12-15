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
TEMPLATE = {"mercadolivre": "https://meli.la/?u={url}"}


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
    return Product("mercadolivre", str(i), f"Oferta {i}", f"https://produto.mercadolivre.com.br/{i}", price, original, fetched_at=at)


def settings(**overrides):
    s = Settings.from_env({}, dotenv=None)
    s.send_interval_seconds = 0
    s.require_affiliate = True
    for k, v in overrides.items():
        setattr(s, k, v)
    return s


def run(s, channels, store, products, backlog=None, builder=None, now=NOW):
    return run_cycle(
        s, channels, builder or AffiliateLinkBuilder(TEMPLATE), store, products,
        backlog or [], now=now, sleep=lambda _: None,
    )


class CycleTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_foreign_price_blocks_old_retry_until_revalidated(self):
        tg = FakeChannel("telegram", fail=True)
        run(settings(), [tg], self.store, [offer(1)])
        later = NOW + timedelta(minutes=5)
        foreign = offer(1, 95, at=later)
        foreign.currency = "USD"
        tg.fail = False
        run(settings(), [tg], self.store, [foreign], now=later)
        run(settings(), [tg], self.store, [offer(1)], now=later)
        run(settings(), [tg], self.store, [], now=later)
        self.assertEqual(len(tg.sent), 1)
        run(settings(), [tg], self.store, [offer(1, 65, at=later + timedelta(seconds=1))],
            now=later + timedelta(seconds=1))
        self.assertIn("65,00", tg.sent[-1])

    def test_malformed_price_keeps_attempt_and_expiry(self):
        tg = FakeChannel("telegram", fail=True)
        run(settings(), [tg], self.store, [offer(1)])
        query = "SELECT state, attempts, expires_at, next_attempt FROM delivery_queue"
        before = self.store.conn.execute(query).fetchone()
        later = NOW + timedelta(minutes=5)
        run(settings(), [tg], self.store, [offer(1, float("nan"), at=later)], now=later)
        self.assertEqual(before, self.store.conn.execute(query).fetchone())
        self.assertEqual(self.store.load_backlog()[0].recheck_after, later)

    def test_marketplace_rejections_reach_queue(self):
        from main import collect_products
        from collectors import MercadoLivreCollector
        tg = FakeChannel("telegram", fail=True)
        run(settings(), [tg], self.store, [offer(1), offer(2)])
        data = {"results": [{"id": "1", "currency_id": "USD"}, {"id": "2", "available_quantity": 0}]}
        items, _ = collect_products([MercadoLivreCollector(["q"], fetch=lambda *_: data)])
        for item in items:
            item.fetched_at = NOW + timedelta(minutes=1)
        run(settings(), [tg], self.store, items, now=NOW + timedelta(minutes=5))
        self.assertEqual(len(tg.sent), 2)
        self.assertEqual([p.external_id for p in self.store.load_backlog()], ["1"])

    def test_price_increase_and_missing_discount_retire_retry(self):
        tg = FakeChannel("telegram", fail=True)
        wa = FakeChannel("whatsapp:x")
        run(settings(), [tg, wa], self.store, [offer(1), offer(2)])
        tg.fail = False
        later = NOW + timedelta(minutes=5)
        run(settings(), [tg, wa], self.store,
            [offer(1, 95, at=later), offer(2, original=None, at=later)], now=later)
        run(settings(), [tg, wa], self.store, [], now=later + timedelta(minutes=5))
        self.assertEqual(len(tg.sent), 2)
        self.assertEqual(self.store.load_backlog(), [])
        self.assertEqual(self.store.conn.execute(
            "SELECT COUNT(*) FROM delivery_queue WHERE state='SENT'").fetchone()[0], 2)

    def test_valid_update_survives_outage_and_preserves_retry(self):
        tg = FakeChannel("telegram", fail=True)
        run(settings(), [tg], self.store, [offer(1)])
        query = "SELECT attempts, expires_at, next_attempt FROM delivery_queue"
        before = self.store.conn.execute(query).fetchone()
        later = NOW + timedelta(seconds=1)
        run(settings(), [tg], self.store, [offer(1, 60, at=later)], now=later)
        self.assertEqual(self.store.conn.execute(query).fetchone(), before)
        tg.fail = False
        run(settings(), [tg], self.store, [], now=NOW + timedelta(minutes=5))
        self.assertIn("60,00", tg.sent[-1])

    def test_telegram_failure_does_not_resend_whatsapp(self):
        tg = FakeChannel("telegram", "html", fail=True)
        wa = FakeChannel("whatsapp:g@g.us")
        channels = [tg, wa]
        products = [offer(1)]
        run(settings(), channels, self.store, products)
        self.assertEqual(len(wa.sent), 1)
        tg.fail = False
        report, _ = run(settings(), channels, self.store, products, now=NOW + timedelta(minutes=5))
        self.assertEqual(len(wa.sent), 1)  # não repostou no WhatsApp
        self.assertEqual(len(tg.sent), 2)  # Telegram tentou de novo e deu certo
        self.assertEqual(report.posted, 1)

    def test_total_failure_persists_once_and_recovers_without_collection(self):
        channels = [FakeChannel("telegram", fail=True), FakeChannel("whatsapp:x", fail=True)]
        s = settings()
        report, backlog = run(s, channels, self.store, [offer(1), offer(1)])
        self.assertEqual((report.posted, report.failed_sends, report.backlog), (0, 2, 1))
        self.assertEqual(self.store.load_backlog(), backlog)
        for channel in channels:
            channel.fail = False
        report, backlog = run(s, channels, self.store, [], self.store.load_backlog(),
                              now=NOW + timedelta(minutes=5))
        self.assertEqual([len(c.sent) for c in channels], [2, 2])
        self.assertEqual(report.posted, 1)
        self.assertEqual(backlog, [])
        self.assertEqual(self.store.load_backlog(), [])

    def test_partial_failure_retries_only_failed_destination_without_collection(self):
        tg = FakeChannel("telegram", fail=True)
        wa = FakeChannel("whatsapp:x")
        channels = [tg, wa]
        report, backlog = run(settings(), channels, self.store, [offer(1)])
        self.assertEqual((report.posted, report.failed_sends, report.backlog), (1, 1, 1))
        self.assertEqual(backlog[0].retry_channels, ("telegram",))
        tg.fail = False
        report, backlog = run(settings(), channels, self.store, [], self.store.load_backlog(),
                              now=NOW + timedelta(minutes=5))
        self.assertEqual((len(tg.sent), len(wa.sent)), (2, 1))
        self.assertEqual((report.posted, backlog), (1, []))

    def test_repeated_failure_does_not_extend_expiry(self):
        tg = FakeChannel("telegram", fail=True)
        s = settings(backlog_max_age_minutes=60)
        original = offer(1, at=NOW - timedelta(minutes=50))
        _, backlog = run(s, [tg], self.store, [original])
        _, backlog = run(s, [tg], self.store, [], backlog, now=NOW + timedelta(minutes=5))
        self.assertEqual(self.store.load_backlog()[0].fetched_at, original.fetched_at)
        tg.fail = False
        _, backlog = run(s, [tg], self.store, [], backlog, now=NOW + timedelta(minutes=11))
        self.assertEqual(len(tg.sent), 2)
        self.assertEqual(backlog, [])
        self.assertEqual(self.store.load_backlog(), [])

    def test_uncertain_destination_is_not_retried_with_confirmed_failure(self):
        from unittest.mock import Mock

        unknown = FakeChannel("whatsapp:x")
        unknown.send = Mock(return_value=SendResult(False, "timeout", uncertain=True))
        tg = FakeChannel("telegram", fail=True)
        channels = [unknown, tg]
        report, _ = run(settings(), channels, self.store, [offer(1)])
        self.assertEqual(report.failed_sends, 1)
        self.assertTrue(self.store.needs_delivery(offer(1), unknown.name, now=NOW))
        tg.fail = False
        _, backlog = run(settings(), channels, self.store, [], self.store.load_backlog(),
                         now=NOW + timedelta(minutes=5))
        unknown.send.assert_called_once()
        self.assertEqual(len(tg.sent), 2)
        self.assertEqual(backlog, [])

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
            "shopee", "1", "Fone", "https://shopee.com.br/1", 50, 100,
            affiliate_url="https://shope.ee/1", fetched_at=NOW - timedelta(hours=12),
        )
        stale_feed = Product(
            "shopee", "2", "Mouse", "https://shopee.com.br/2", 50, 100,
            affiliate_url="https://shope.ee/2", fetched_at=NOW - timedelta(hours=30),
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
