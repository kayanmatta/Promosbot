import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from tests import helpers  # noqa: F401
import delivery_admin
from main import InstanceLock
from notifiers import BaileysWhatsAppChannel, SendResult, TelegramChannel, WhatsAppChannel
from storage import SeenStore
from tests.test_cycle import NOW, FakeChannel, offer, run, settings


class UncertainTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name).resolve() / "test.db")
        self.db = SeenStore(self.path)
        self.addCleanup(self.db.close)
        self.channel = FakeChannel("whatsapp:private")
        self.channel.send = Mock(side_effect=TimeoutError("sensitive detail"))

    def uncertain(self, now=NOW):
        report, _ = run(settings(), [self.channel], self.db, [offer(1, at=now)], now=now)
        self.assertEqual((report.uncertain_sends, report.failed_sends, report.posted), (1, 0, 0))
        return delivery_admin.list_unknown(self.db.conn)[0]["id"]

    def test_lost_confirmation_survives_restart_expiry_and_new_price(self):
        job = self.uncertain()
        self.db.close()
        later = NOW + timedelta(days=10)
        with SeenStore(self.path) as db:
            run(settings(), [self.channel], db, [offer(1, price=20, at=later)], now=later)
            self.channel.send.assert_called_once()
            self.assertEqual(db.conn.execute("SELECT state,last_error FROM delivery_queue").fetchall(),
                             [("UNKNOWN", "unconfirmed")])
            with self.assertRaises(ValueError):
                db.resolve_unknown(job, "retry", later)
            self.assertEqual(len(delivery_admin.list_unknown(db.conn)), 1)
            db.resolve_unknown(job, "expire", later)
            self.assertEqual(db.conn.execute("SELECT state FROM delivery_queue").fetchone()[0], "EXPIRED")
            self.assertTrue(db.needs_delivery(offer(1), self.channel.name, now=later))

    def test_explicit_retry_once_preserves_attempt_and_deadline(self):
        job = self.uncertain()
        with self.assertRaises(ValueError):
            self.db.resolve_unknown(job, "expire", NOW)
        self.db.resolve_unknown(job, "retry", NOW)
        with self.assertRaises(ValueError):
            self.db.resolve_unknown(job, "retry", NOW)
        self.channel.send = Mock(return_value=SendResult(True, message_id="received"))
        run(settings(), [self.channel], self.db, [])
        self.channel.send.assert_called_once()
        rows = self.db.conn.execute("SELECT state,attempts,message_id,expires_at FROM delivery_queue ORDER BY id")
        old, new = rows.fetchall()
        self.assertEqual(old[:3], ("FAILED", 1, None))
        self.assertEqual(new, ("SENT", 1, "received", old[3]))
        self.assertEqual(self.db.conn.execute("SELECT action,previous_error,replacement_id FROM delivery_resolutions")
                         .fetchone(), ("retry", "unconfirmed", job + 1))

    def test_admin_requires_confirmation_and_lock(self):
        job = self.uncertain(datetime.now(timezone.utc))
        args = ["--db", self.path]
        out = io.StringIO()
        with redirect_stdout(out):
            delivery_admin.main(args + ["list"])
        self.assertEqual(json.loads(out.getvalue())[0]["id"], job)
        for private in ("private", "https://", "sensitive detail"):
            self.assertNotIn(private, out.getvalue())
        resolve = args + ["sent", "--id", str(job)]
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            delivery_admin.main(resolve)
        resolve += ["--confirm", f"sent:{job}"]
        lock = InstanceLock(self.path + ".lock")
        self.assertTrue(lock.acquire())
        try:
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                delivery_admin.main(resolve)
        finally:
            lock.release()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(delivery_admin.main(resolve), 0)
        self.assertFalse(self.db.needs_delivery(offer(1), self.channel.name))
        self.assertEqual(delivery_admin.list_unknown(self.db.conn), [])
        self.channel.send.assert_called_once()

    def test_rollback_of_manual_confirmation(self):
        job = self.uncertain()
        with patch.object(self.db, "_publish_history", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.db.resolve_unknown(job, "sent", NOW)
        self.assertEqual(len(delivery_admin.list_unknown(self.db.conn)), 1)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM delivery_resolutions").fetchone()[0], 0)

    def test_provider_identifiers(self):
        tg = TelegramChannel("test", "room")
        with patch("notifiers.open_url", return_value=b'{"ok":true,"result":{"message_id":42}}'):
            run(settings(), [tg], self.db, [offer(1)])
        self.assertEqual(self.db.conn.execute("SELECT state,message_id FROM delivery_queue").fetchone(),
                         ("SENT", "42"))
        worker = Mock()
        worker.request.return_value = {"ok": True, "message_id": "abc"}
        channel = BaileysWhatsAppChannel("group", worker=worker)
        self.assertEqual(channel.send("test").message_id, "abc")
        worker.request.return_value = {"ok": False, "uncertain": True, "message_id": "pending"}
        run(settings(), [channel], self.db, [offer(2)])
        self.assertEqual(delivery_admin.list_unknown(self.db.conn)[0]["message_id"], "pending")

    @patch("notifiers.download", return_value=b"image")
    def test_malformed_confirmation_does_not_fallback(self, image):
        with patch("notifiers.open_url", return_value=b"invalid") as request:
            result = TelegramChannel("test", "room").send("test", "https://example.invalid/img")
        request.assert_called_once()
        self.assertTrue(result.uncertain)

    def test_pending_evolution_response_is_unknown(self):
        channel = WhatsAppChannel("https://example.invalid", "", "instance", "room")
        with patch("notifiers.open_url", return_value=b'{"status":"PENDING","key":{"id":"xyz"}}'):
            run(settings(), [channel], self.db, [offer(1)])
        self.assertEqual(delivery_admin.list_unknown(self.db.conn)[0]["message_id"], "xyz")
        with patch("notifiers.open_url", return_value=b'{"status":"SERVER_ACK","key":{"id":"abc"}}'):
            self.assertTrue(channel.send("test").ok)
