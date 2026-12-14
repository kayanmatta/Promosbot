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

    def test_duplicate_and_legitimate_repost(self):
        a = FakeChannel("a")
        run(settings(), [a], self.db, [offer(1), offer(1)])
        self.restart()
        run(settings(), [a], self.db, [offer(1)])
        later = NOW + timedelta(days=8)
        run(settings(), [a], self.db, [offer(1, price=40, at=later)], now=later)
        self.assertEqual(self.rows(), [("a", "SENT", 1)] * 2)
