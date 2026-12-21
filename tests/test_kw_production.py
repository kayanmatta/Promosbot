import json
import unittest
import tempfile
from pathlib import Path
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from config import Settings
from kw_production import main, report_round, status
from kw_v23 import admin_status, collect_signals, source_ids
from kw_radar_intake import RadarIntake
from storage import SeenStore
from tests.test_v23 import LISTING, preview, product

NOW = datetime.now(timezone.utc)
FAMILY = "https://www.mercadolivre.com.br/fone/p/MLB987654321"


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")
        self.addCleanup(self.store.close)
        self.cfg = Settings(v23_enabled=True, require_affiliate=True, admission_mode="active",
                            v23_telegram_channels=["ofertaskw"], min_discount_pct=20,
                            promo_admission="0,0,0,0")
        self.p = replace(product("mercadolivre", LISTING, "MLB123456789"), seller="123",
                         fetched_at=NOW, availability=replace(
                             product("mercadolivre", LISTING, "MLB123456789").availability, checked_at=NOW.isoformat()))

    def test_status_does_not_claim_authorization(self):
        s = status(self.cfg)
        self.assertFalse(s["publicacao"])
        self.assertFalse(s["acesso_comercial_confirmado"])
        self.assertFalse(s["mercado_livre"]["publication_configured"])
        self.assertNotIn("token", json.dumps(s).lower())

    def test_catalog_hints_from_telegram_not_discarded(self):
        products, counts = collect_signals(
            self.store, self.cfg, None,
            request=lambda *_: (200,"",preview(link=FAMILY).encode()), now=NOW)
        self.assertEqual(products, [])
        self.assertEqual(counts["ml_catalog_only"], 1)
        rows, _ = RadarIntake(self.store, source_ids(self.cfg)).page()
        self.assertEqual(rows[0]["received_url"], FAMILY)
        self.assertNotIn("price", rows[0])

    def test_preview_does_not_construct_converters_or_channels(self):
        fetch = Mock(return_value=([self.p], Counter(), [], NOW, False))
        with patch("kw_v23.Builder", side_effect=AssertionError("conversion")), \
             patch("main.build_channels", side_effect=AssertionError("send")):
            out = report_round(self.store, self.cfg, diagnostic=True, collect=fetch)
        self.assertEqual(out["observacoes_verificadas"], 1)
        self.assertFalse(out["publicacao"])
        self.assertFalse(out["historico_persistido"])
        self.assertEqual(out["previas"][0]["url_original"], LISTING)
        self.assertNotIn("matt_word", out["previas"][0]["texto_previa"])
        self.assertTrue(self.cfg.require_affiliate)

    def test_failed_source_never_qualifies(self):
        out = report_round(self.store, self.cfg, diagnostic=False,
                           collect=lambda *a, **k: ([self.p], Counter(), [], NOW, True))
        self.assertEqual(out["qualificados_sem_link"], 0)
        self.assertEqual(out["previas"], [])
        self.assertFalse(out["historico_persistido"])
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM price_history").fetchone()[0], 0)

    def test_start_blocks_missing_commercial_access(self):
        with patch("kw_production.Settings.from_env", return_value=self.cfg), \
             patch("main.main") as engine:
            self.assertEqual(main(["start", "--once"]), 2)
            engine.assert_not_called()

    def test_recent_hint_without_product_is_not_offer(self):
        RadarIntake(self.store, source_ids(self.cfg)).ingest(
            "telegram-public:ofertaskw", "signal", FAMILY, NOW-timedelta(seconds=1), NOW)
        out = report_round(self.store, self.cfg, diagnostic=True,
                           collect=lambda *a, **k: ([], Counter(), [], NOW, False))
        self.assertEqual(out["observacoes_verificadas"], 0)
        self.assertEqual(out["previas"], [])
        self.assertEqual(out["pistas"][0]["estado"], "sinal_sem_preco_verificado")
        self.assertNotIn("preco", out["pistas"][0])

    def test_collect_persists_preview_without_delivery(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "test.sqlite"
            with SeenStore(str(db)) as store:
                report = report_round(store, self.cfg, diagnostic=False,
                                      collect=lambda *a, **k: ([self.p], Counter(), [], NOW, False))
                self.assertTrue(report["historico_persistido"])
                self.assertEqual(store.conn.execute("SELECT count(*) FROM price_history").fetchone()[0], 1)
                self.assertEqual(store.conn.execute("SELECT count(*) FROM delivery_queue").fetchone()[0], 0)
            saved = admin_status(db, self.cfg)["ml_preview"]
            self.assertEqual(saved["observacoes_verificadas"], 1)
            self.assertFalse(saved["publicacao"])
