import html
import sqlite3
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from formatter import format_html, shorten, telegram_size
from main import main
from notifiers import SendResult, TelegramChannel
from storage import SeenStore
from tests.test_cycle import FakeChannel, offer, run, settings


class Lifecycle(unittest.TestCase):
    def test_links_and_conditions(self):
        link = "https://example.org/" + "a" * 5000 + "?x=1&y=2"
        product = replace(offer(1), title="🚀" * 90, price_context="x" * 5000,
                          coupon="A&B", coupon_note="mínimo < 3", note="à vista")
        text = format_html(product, link, "afiliado " + "x" * 3880)
        self.assertLessEqual(telegram_size(text), 4096)
        for part in (html.escape(link), "</a>", "A&amp;B", "mínimo &lt; 3",
                     "à vista", "afiliado", "50,00", "</i>"):
            self.assertIn(part, text)
        self.assertEqual(text.count("<b>"), text.count("</b>"))

    def test_short(self):
        self.assertEqual(shorten("abc def ghi", 8), "abc def…")
        self.assertEqual(shorten("abc", 0), "")
        self.assertEqual(shorten("🚀" * 9999, 3), "🚀🚀…")

    @patch("notifiers.download", return_value=b"fake")
    def test_boundaries(self, download):
        channel = TelegramChannel("fake", "fake")
        channel._call = Mock(return_value=SendResult(True))
        for size, method in [(512, "sendPhoto"), (513, "sendMessage"), (2048, "sendMessage")]:
            text = "<b>" + "🚀" * size + "</b>"
            channel.send(text, "fake")
            self.assertEqual(channel._call.call_args.args[0], method)
            self.assertIn(text, channel._call.call_args.args[1].values())
        self.assertTrue(channel.send("🚀" * 2049).permanent)
        self.assertEqual(channel._call.call_count, 3)
        download.assert_called_once()

    def test_preparation_budget(self):
        with SeenStore(":memory:") as store:
            channel = FakeChannel("a", "html")
            run(settings(), [channel], store, [replace(offer(1), note="x" * 5000)])
            with patch("main.format_html", side_effect=ValueError()):
                run(settings(), [channel], store, [offer(2)])
                run(settings(), [channel], store, [])
            rows = store.conn.execute("SELECT state, attempts, last_error FROM delivery_queue")
            self.assertEqual(rows.fetchall(), [("FAILED", 0, "format")] * 2)
            self.assertFalse(channel.sent)

    def once(self, collector, error=None):
        config = settings(db_path=":memory:", telegram_bot_token="fake", telegram_chat_id="fake",
                          search_queries=["test"], require_affiliate=False)
        worker = Mock()
        with (patch("main.Settings.from_env", return_value=config), patch("main.setup_logging"),
              patch("main.signal.signal"), patch("main.build_collectors", return_value=[collector]),
              patch("main.build_channels", return_value=([FakeChannel("a")], worker)),
              patch("main._alert"), patch("main.SeenStore", wraps=SeenStore, side_effect=error)):
            code = main(["--once"])
        worker.close.assert_called_once()
        return code

    def test_exit(self):
        collector = Mock(source="fake", stale_seconds=0, partial=False)
        collector.collect.return_value = []
        self.assertEqual(self.once(collector), 0)
        collector.collect.side_effect = ValueError()
        self.assertEqual(self.once(collector), 1)
        self.assertEqual(self.once(collector, sqlite3.DatabaseError()), 1)

    def test_shutdown(self):
        collector = Mock(source="fake")
        collector.collect.side_effect = KeyboardInterrupt()
        self.assertEqual(self.once(collector), 130)

    def test_interrupted_confirmation(self):
        with SeenStore(":memory:") as store:
            channel = FakeChannel("a")
            with patch.object(store, "_publish_history", side_effect=KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
                run(settings(), [channel], store, [offer(1)])
            run(settings(), [channel], store, [offer(1)])
            self.assertEqual(len(channel.sent), 1)
            self.assertEqual(store.conn.execute("SELECT state FROM delivery_queue").fetchone(), ("UNKNOWN",))
