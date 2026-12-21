import io
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from tests import helpers  # noqa: F401
from config import Settings
from main import InstanceLock, build_collectors, main
from storage import SeenStore
from tests.test_cycle import NOW, offer, settings
from utils import HttpError


class SimulationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "production-simulated.db"
        self.config = settings(
            db_path=str(self.path), log_file=str(self.path.with_suffix(".log")),
            ml_api_enabled=True, ml_client_id="fake", ml_client_secret="fake", ml_refresh_token="fake", ml_access_token="test",
            telegram_bot_token="fake", telegram_chat_id="room", whatsapp_enabled=True, whatsapp_mode="baileys",
            whatsapp_targets=["1@g.us"], alert_after_empty_cycles=1, require_affiliate=False,
            search_queries=["test"], ml_pause_seconds=0,
        )
        self.read_settings = Settings.from_env
        self.load = self.guard("main.Settings.from_env", return_value=self.config)
        self.logging = self.guard("main.setup_logging")
        self.guard("main.signal.signal")
        self.blocked = [self.guard(name, side_effect=AssertionError(name)) for name in (
            "main.BaileysWorker", "notifiers.TelegramChannel.send", "notifiers.TelegramChannel.send_alert",
            "notifiers.WhatsAppChannel.send", "notifiers.BaileysWhatsAppChannel.send", "main._alert",
            "mercadolivre_auth.MercadoLivreAuth._refresh", "urllib.request.urlopen", "utils.open_request", "subprocess.Popen",
        )]

    def guard(self, name, **kwargs):
        patcher = patch(name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def simulate(self, *args):
        output = io.StringIO()
        with redirect_stdout(output), patch("main.SeenStore", wraps=SeenStore) as stores, \
                patch("main.InstanceLock") as lock:
            self.assertEqual(main(list(args)), 0)
        lock.assert_not_called()
        for call in stores.call_args_list:
            self.assertEqual(call.args, (":memory:",))
        if "--collect-only" in args:
            stores.assert_not_called()
        for blocked in self.blocked:
            blocked.assert_not_called()
        self.assertEqual(self.logging.call_args.args[1], "")
        return output.getvalue()

    def test_demo_always_offline_even_with_collect_only(self):
        collectors = self.guard("main.build_collectors")
        for args in (["--demo"], ["--demo", "--collect-only"], ["--demo", "--dry-run"]):
            self.assertIn("Air Fryer", self.simulate(*args))
        self.load.assert_not_called()
        collectors.assert_not_called()

    def test_production_state_untouched_even_with_active_instance(self):
        product = offer(1)
        with SeenStore(str(self.path)) as db:
            db.stage([(product, ["telegram"], NOW + timedelta(hours=1))], NOW)
            db.claim(product, "telegram", NOW)
            db.record_price(offer(2), NOW)
            db.mark_sent(offer(2), "telegram", NOW)
            db.set_kv("sample", "static")
            before = list(db.conn.iterdump())
            lock = InstanceLock(str(self.path) + ".lock")
            self.assertTrue(lock.acquire())
            try:
                with patch("main.collect_products", return_value=([offer(3, at=self.current_time())], [])):
                    self.assertIn("Prévia", self.simulate("--once", "--dry-run"))
                    self.assertIn("Oferta 3", self.simulate("--collect-only"))
                    self.simulate("--demo")
            finally:
                lock.release()
            self.assertEqual(before, list(db.conn.iterdump()))

    @staticmethod
    def current_time():
        from datetime import datetime, timezone
        return datetime.now(timezone.utc)

    def test_disabled_ml_diagnostics_never_fetch(self):
        self.config.ml_api_enabled = False
        with patch("utils.open_url", side_effect=AssertionError("network")) as fetch:
            self.simulate("--collect-only")
        fetch.assert_not_called()

    def test_missing_ml_collector_suspends_old_queue(self):
        self.config.ml_access_token = ""
        with patch("main.run_cycle", wraps=__import__("main").run_cycle) as cycle:
            self.simulate("--once", "--dry-run")
        self.assertIn("mercadolivre", cycle.call_args.kwargs["suspended_sources"])

    def test_diagnostics_collect_but_never_refresh_on_401(self):
        for args in (["--once", "--dry-run"], ["--collect-only"]):
            with patch("utils.open_url", side_effect=HttpError(401)) as fetch, \
                    self.assertLogs("promos", level="WARNING") as logs:
                self.simulate(*args)
            fetch.assert_called_once()
            self.assertIn("sem renovação OAuth", str(logs.output))
            self.load.assert_called_with(read_only=True)
            self.assertFalse(self.path.exists())

    def test_no_oauth_capability_or_shared_cache(self):
        self.config.kabum_unofficial = True
        self.assertTrue(any("KABUM_UNOFFICIAL_API" in note for note in self.config.warnings(diagnostic=True)))
        self.config.shopee_feed_url = "https://example.invalid/feed"
        store = Mock()
        first = build_collectors(self.config, store, diagnostic=True)
        second = build_collectors(self.config, store, diagnostic=True)
        self.assertFalse(first[0].auth.oauth)
        self.assertIsNone(first[0].auth.store)
        self.assertFalse(first[0].allow_refresh)
        self.assertIsNot(first[1], second[1])
        self.assertEqual(store.mock_calls, [])
        self.config.ml_access_token = ""
        self.assertFalse(any(c.source == "mercadolivre"
                             for c in build_collectors(self.config, store, diagnostic=True)))

    def test_collect_only_calls_source_and_lists_without_building_channels(self):
        channels = self.guard("main.build_channels")
        response = b'{"results":[{"title":"example","permalink":"https://produto.mercadolivre.com.br/test","price":10}]}'
        with patch("utils.open_url", return_value=response) as fetch:
            self.assertIn("example", self.simulate("--collect-only", "--dry-run"))
        fetch.assert_called_once()
        channels.assert_not_called()

    def test_read_only_configuration_does_not_chmod(self):
        sample = self.path.with_suffix(".txt")
        sample.write_text("POLL_MINUTES=12", encoding="utf-8")
        with patch("config._restrict_permissions") as permissions:
            loaded = self.read_settings({}, dotenv=sample, read_only=True)
        self.assertEqual(loaded.poll_minutes, 12)
        permissions.assert_not_called()

    def test_publish_path_still_stops_at_busy_lock(self):
        with patch("main.InstanceLock") as lock, patch("main.SeenStore") as store, \
                patch("main.build_channels") as channels:
            lock.return_value.acquire.return_value = False
            with self.assertLogs("promos", level="ERROR"):
                self.assertEqual(main(["--once"]), 1)
        lock.assert_called_once_with(str(self.path) + ".lock")
        store.assert_not_called()
        channels.assert_not_called()
