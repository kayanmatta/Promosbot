import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from tests import helpers  # noqa: F401
from notifiers import SendResult, TelegramChannel
from storage import SCHEMA_VERSION, SeenStore
from tests.test_cycle import NOW, FakeChannel, offer, run, settings


class QueueTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name) / "queue.db")
        self.db = SeenStore(self.path)
        self.addCleanup(self.db.close)

    def restart(self):
        self.db.close()
        self.db = SeenStore(self.path)
        self.addCleanup(self.db.close)

    def rows(self):
        return self.db.conn.execute("SELECT channel,state,attempts FROM delivery_queue ORDER BY id").fetchall()

    def test_upgrade_and_rollback(self):
        self.db.mark_sent(offer(2), "a", NOW)
        self.db.save_backlog([offer(1)], NOW)
        self.db.set_kv("example", "value")
        self.db.conn.execute("DROP TABLE delivery_queue")
        self.db.conn.execute("PRAGMA user_version=3")
        self.db.close()
        original = SeenStore._create_schema

        def interrupt(store, version):
            original(store, version)
            raise RuntimeError("interrupted")

        with patch.object(SeenStore, "_create_schema", interrupt), self.assertRaises(RuntimeError):
            SeenStore(self.path)
        conn = sqlite3.connect(self.path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 3)
        self.assertFalse(conn.execute("SELECT 1 FROM sqlite_master WHERE name='delivery_queue'").fetchone())
        conn.close()
        self.restart()
        self.assertEqual(self.db.conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(self.db.get_kv("example"), "value")
        self.assertFalse(self.db.needs_delivery(offer(2), "a", now=NOW))
        run(settings(), [FakeChannel("a")], self.db, [])
        self.assertEqual(self.rows(), [("a", "SENT", 1)])
        self.assertEqual(self.db.load_backlog(), [])

    def test_interruption_and_independent_recovery(self):
        a, b = FakeChannel("a"), FakeChannel("b")
        with patch.object(a, "send", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            run(settings(), [a, b], self.db, [offer(1)])
        self.restart()
        self.assertEqual(self.rows(), [("a", "PROCESSING", 1), ("b", "PENDING", 0)])
        run(settings(), [a, b], self.db, [])
        run(settings(), [a, b], self.db, [offer(1, price=40)])
        self.assertEqual(self.rows(), [("a", "UNKNOWN", 1), ("b", "SENT", 1)])
        self.assertFalse(a.sent)
        self.assertEqual(len(b.sent), 1)

    def test_atomic_claim_and_history(self):
        product = offer(1)
        self.db.stage([(product, ["a"], NOW)], NOW)
        job = self.db.claim(product, "a", NOW)
        self.assertIsNone(self.db.claim(product, "a", NOW))
        with patch.object(self.db, "_write_sent", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.db.finish(job, "SENT", NOW)
        self.assertEqual(self.rows(), [("a", "PROCESSING", 1)])
        self.assertTrue(self.db.needs_delivery(product, "a", now=NOW))
        self.db.finish(job, "SENT", NOW)
        self.assertFalse(self.db.needs_delivery(product, "a", now=NOW))
        with self.assertRaises(RuntimeError):
            self.db.finish(job, "RETRY", NOW)

    def test_telegram_chats_have_separate_identity_and_respect_legacy_history(self):
        first = TelegramChannel("test", "first")
        second = TelegramChannel("test", "second")
        self.db.mark_sent(offer(2), "telegram", NOW)
        with patch.object(TelegramChannel, "send", return_value=SendResult(True)) as send:
            for channel in (first, second, first):
                run(settings(), [channel], self.db, [offer(1), offer(2)])
        self.assertEqual(send.call_count, 2)
        self.assertEqual(len({row[0] for row in self.rows()}), 2)

    def test_expiry_after_restart(self):
        run(settings(), [FakeChannel("a", fail=True)], self.db, [offer(1)])
        self.restart()
        run(settings(), [FakeChannel("a")], self.db, [], now=NOW + timedelta(hours=2))
        self.assertEqual(self.rows(), [("a", "EXPIRED", 1)])

    def test_backoff_survives_restart_and_refresh(self):
        a = FakeChannel("a", fail=True)
        s = settings(delivery_max_attempts=3)
        with patch("main.random.uniform", side_effect=lambda low, high: high):
            run(s, [a], self.db, [offer(1)])
            self.restart()
            for seconds, attempts in [(59, 1), (60, 2), (179, 2), (180, 3), (300, 3)]:
                later = NOW + timedelta(seconds=seconds)
                run(s, [a], self.db, [offer(1, at=later)], now=later)
                self.assertEqual(len(a.sent), attempts)
        self.assertEqual(self.rows(), [("a", "FAILED", 3)])
        self.assertEqual(self.db.conn.execute("SELECT expires_at FROM delivery_queue").fetchone()[0],
                         (NOW + timedelta(hours=1)).isoformat())

    def test_retry_after_holds_only_one_destination(self):
        a, b = FakeChannel("a"), FakeChannel("b")
        s = settings()
        with patch.object(a, "send", return_value=SendResult(False, retry_after=600)):
            run(s, [a, b], self.db, [offer(1)])
        self.restart()
        run(s, [a, b], self.db, [offer(2)], now=NOW + timedelta(minutes=5))
        self.assertEqual(len(b.sent), 2)
        self.assertFalse(a.sent)
        run(s, [a, b], self.db, [], now=NOW + timedelta(minutes=10))
        self.assertEqual(len(a.sent), 2)

    def test_permanent_failure_and_retry_past_expiry(self):
        a, b = FakeChannel("a"), FakeChannel("b")
        with patch.object(a, "send", return_value=SendResult(False, permanent=True)), \
                patch.object(b, "send", return_value=SendResult(False, retry_after=4000)):
            run(settings(), [a, b], self.db, [offer(1)])
        run(settings(), [a, b], self.db, [offer(1)], now=NOW + timedelta(minutes=5))
        self.assertEqual(self.rows(), [("a", "FAILED", 1), ("b", "EXPIRED", 1)])

    def test_attempt_budget_does_not_starve_second_destination(self):
        a, b = FakeChannel("a", fail=True), FakeChannel("b")
        s = settings(delivery_attempts_per_cycle=1)
        run(s, [a, b], self.db, [offer(1)])
        self.assertEqual(self.rows(), [("a", "RETRY", 1), ("b", "PENDING", 0)])
        run(s, [a, b], self.db, [], now=NOW + timedelta(minutes=5))
        self.assertEqual((len(a.sent), len(b.sent)), (1, 1))

    def test_invalid_limits(self):
        from config import Settings
        for name in ("DELIVERY_MAX_ATTEMPTS", "DELIVERY_ATTEMPTS_PER_CYCLE"):
            for value in ("0", "-1", "abc", "10001"):
                errors = Settings.from_env({name: value}, dotenv=None).validate(dry_run=True)
                self.assertTrue(any(name in error for error in errors))

    @patch("notifiers.download", return_value=b"image")
    def test_telegram_rate_limit_uses_queue_only(self, image):
        from tests.test_utils import _http_error
        error = _http_error(429, {"Retry-After": "700"}, b'{"parameters":{"retry_after":900}}')
        with patch("utils.open_request", side_effect=error) as opened:
            result = TelegramChannel("test", "chat").send("test", "https://example.invalid/img")
        opened.assert_called_once()
        self.assertFalse(result.permanent or result.uncertain or result.ok)
        self.assertEqual(result.retry_after, 900)

    def test_duplicate_and_legitimate_repost(self):
        a = FakeChannel("a")
        run(settings(), [a], self.db, [offer(1), offer(1)])
        self.restart()
        run(settings(), [a], self.db, [offer(1)])
        later = NOW + timedelta(days=8)
        run(settings(), [a], self.db, [offer(1, price=40, at=later)], now=later)
        self.assertEqual(self.rows(), [("a", "SENT", 1)] * 2)
