from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
import sqlite3

from kw_coupons import deactivate, ingest_message, list_active


class KwCouponTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "kw_auto.db"

    def tearDown(self):
        self.temp.cleanup()

    def test_explicit_codes_and_coupon_fields(self):
        result = ingest_message(
            self.db_path,
            "Use o cupom: PRECOSPECIALML | 25% OFF | Compra mínima: R$ 199 | "
            "Desconto máx: R$ 100 | Válido até 31.12.2027 | https://meli.la/abc",
            "WhatsApp Mercado Livre",
            captured_at=datetime(2026, 12, 20, 12, tzinfo=timezone.utc),
        )
        self.assertEqual(result["codigos"], ["PRECOSPECIALML"])
        self.assertEqual(result["novos"], 1)
        coupon = list_active(self.db_path)[0]
        self.assertEqual(coupon["codigo"], "PRECOSPECIALML")
        self.assertEqual(coupon["percentual"], 25)
        self.assertEqual(coupon["compra_minima"], 199)
        self.assertEqual(coupon["desconto_maximo"], 100)
        self.assertIn("31.12.2027", coupon["validade_texto"])
        self.assertIsNotNone(coupon["validade"])
        self.assertEqual(coupon["link"], "https://meli.la/abc")
        self.assertEqual(coupon["loja"], "mercadolivre")

    def test_code_with_digits_and_missing_fields_remain_null(self):
        result = ingest_message(
            self.db_path,
            "🎟️ CUPOMNAHORA30 👉 30% OFF Compra mínima: R$1 | Desconto máx: R$500",
            "Telegram Afiliados e Criadores Mercado Livre",
        )
        self.assertEqual(result["codigos"], ["CUPOMNAHORA30"])
        coupon = list_active(self.db_path)[0]
        self.assertEqual(coupon["percentual"], 30)
        self.assertEqual(coupon["compra_minima"], 1)
        self.assertEqual(coupon["desconto_maximo"], 500)
        self.assertIsNone(coupon["validade"])
        self.assertIsNone(coupon["validade_texto"])
        self.assertIn(coupon["link"], (None, ""))

    def test_rejects_common_words_numbers_percentages_and_urls(self):
        result = ingest_message(
            self.db_path,
            "Use o cupom abaixo, desconto exclusivo. 35% OFF R$ 500 https://meli.la/CUPOM20",
            "telegram",
        )
        self.assertEqual(result["capturados"], 0)
        self.assertEqual(list_active(self.db_path), [])
        lowercase = ingest_message(
            self.db_path, "Cupom: cupomespecial 20% OFF", "telegram"
        )
        self.assertEqual(lowercase["capturados"], 0)

    def test_shared_expiry_text_applies_to_multiple_codes_without_year_guess(self):
        result = ingest_message(
            self.db_path,
            "🎟️ MELIGARANTE35 👉 35% OFF Compra mínima: R$1 | Desconto máx: R$500 "
            "https://bit.ly/a 🎟️ MAISOFERTAS35 👉 35% OFF Compra mínima: R$1 | "
            "Desconto máx: R$500 https://bit.ly/b\nVálidos até 02.01, enquanto durarem os estoques.",
            "Telegram Mercado Livre",
            captured_at=datetime(2026, 12, 18, 12, tzinfo=timezone.utc),
        )
        self.assertEqual(result["codigos"], ["MELIGARANTE35", "MAISOFERTAS35"])
        coupons = {row["codigo"]: row for row in list_active(self.db_path)}
        self.assertEqual(coupons["MELIGARANTE35"]["validade_texto"],
                         "Válidos até 02.01, enquanto durarem os estoques")
        self.assertIsNone(coupons["MELIGARANTE35"]["validade"])
        self.assertEqual(coupons["MAISOFERTAS35"]["validade_texto"],
                         coupons["MELIGARANTE35"]["validade_texto"])

    def test_multiple_codes_keep_their_own_rules(self):
        ingest_message(
            self.db_path,
            "🎟️ PRIMEIRO30 👉 30% OFF Compra mínima: R$ 1 | Desconto máx: R$ 50 "
            "https://bit.ly/a 🎟️ SEGUNDO40 👉 20% OFF Compra mínima: R$ 99 | "
            "Desconto máx: R$ 60 https://bit.ly/b",
            "Telegram Mercado Livre",
        )
        coupons = {row["codigo"]: row for row in list_active(self.db_path)}
        self.assertEqual(coupons["PRIMEIRO30"]["percentual"], 30)
        self.assertEqual(coupons["PRIMEIRO30"]["compra_minima"], 1)
        self.assertEqual(coupons["PRIMEIRO30"]["desconto_maximo"], 50)
        self.assertEqual(coupons["SEGUNDO40"]["percentual"], 20)
        self.assertEqual(coupons["SEGUNDO40"]["compra_minima"], 99)
        self.assertEqual(coupons["SEGUNDO40"]["desconto_maximo"], 60)

    def test_dedup_preserves_known_values_and_expired_coupon_stays_expired(self):
        at = 1_800_000_000.0
        ingest_message(self.db_path,
                       "Cupom: CUPOMNAHORA30 30% OFF Compra mínima R$ 100 "
                       "Desconto máx R$ 500 Válido até 31.12.2027 https://meli.la/abc",
                       "telegram Mercado Livre", at)
        ingest_message(self.db_path, "Cupom: CUPOMNAHORA30", "whatsapp", at + 10)
        coupon = list_active(self.db_path)[0]
        self.assertEqual(coupon["percentual"], 30)
        self.assertEqual(coupon["compra_minima"], 100)
        self.assertEqual(coupon["desconto_maximo"], 500)
        self.assertEqual(coupon["link"], "https://meli.la/abc")
        self.assertEqual(coupon["fonte"], "telegram Mercado Livre | whatsapp")

        expired = ingest_message(
            self.db_path, "Cupom CUPOMNAHORA30 do Mercado Livre esgotou", "whatsapp", at + 20
        )
        self.assertEqual(expired["expirados"], 1)
        self.assertEqual(list_active(self.db_path), [])
        replay = ingest_message(
            self.db_path, "Cupom: CUPOMNAHORA30 35% OFF", "telegram", at + 30
        )
        self.assertEqual(replay["atualizados"], 1)
        self.assertEqual(list_active(self.db_path), [])

    def test_esgotou_requires_coupon_and_store_and_explicit_code_targets_only_one(self):
        at = 1_800_000_000.0
        ingest_message(self.db_path, "Cupom: PRIMEIRO30 do Mercado Livre 30% OFF", "whatsapp Mercado Livre", at)
        ingest_message(self.db_path, "Cupom: SEGUNDO30 do Mercado Livre 20% OFF", "whatsapp Mercado Livre", at + 60)
        no_store = ingest_message(self.db_path, "Cupom PRIMEIRO30 esgotou", "whatsapp", at + 90)
        self.assertEqual(no_store["expirados"], 0)

        targeted = ingest_message(
            self.db_path, "Cupom PRIMEIRO30 do Mercado Livre esgotou",
            "whatsapp", at + 120,
        )
        self.assertEqual(targeted["expirados"], 1)
        self.assertEqual([row["codigo"] for row in list_active(self.db_path)], ["SEGUNDO30"])

    def test_store_level_esgotou_expires_only_latest_recent_coupon(self):
        at = 1_800_000_000.0
        ingest_message(self.db_path, "Cupom: PRIMEIRO30 do Mercado Livre 30% OFF", "whatsapp Mercado Livre", at)
        ingest_message(self.db_path, "Cupom: SEGUNDO30 do Mercado Livre 20% OFF", "whatsapp Mercado Livre", at + 60)
        result = ingest_message(
            self.db_path, "O cupom do Mercado Livre esgotou", "whatsapp", at + 120
        )
        self.assertEqual(result["expirados"], 1)
        self.assertEqual([row["codigo"] for row in list_active(self.db_path)], ["PRIMEIRO30"])

    def test_explicit_full_date_expires_in_active_listing(self):
        ingest_message(
            self.db_path,
            "Código: EXPIRADO30 30% OFF Válido até 01.01.2020",
            "Mercado Livre",
            captured_at=datetime(2026, 12, 20, 12, tzinfo=timezone.utc),
        )
        self.assertEqual(list_active(self.db_path), [])

    def test_legacy_schema_migrates_incrementally_and_deactivation_persists(self):
        connection = sqlite3.connect(self.db_path)
        connection.execute("""CREATE TABLE cupons (
            id INTEGER PRIMARY KEY, codigo TEXT NOT NULL UNIQUE, percentual REAL, valor REAL,
            compra_minima REAL, desconto_maximo REAL, validade REAL, fonte TEXT NOT NULL DEFAULT '',
            link TEXT NOT NULL DEFAULT '', capturado_em REAL NOT NULL,
            ativo INTEGER NOT NULL DEFAULT 1)""")
        connection.commit()
        connection.close()

        ingest_message(self.db_path, "Cupom: CUPOMNAHORA30 do Mercado Livre 30% OFF", "Canal WA", 100)
        row = list_active(self.db_path)[0]
        self.assertEqual(row["link"], "")
        self.assertTrue(deactivate(self.db_path, "CUPOMNAHORA30"))
        ingest_message(self.db_path, "Cupom: CUPOMNAHORA30 35% OFF", "Telegram", 110)
        self.assertEqual(list_active(self.db_path), [])
        connection = sqlite3.connect(self.db_path)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(cupons)")}
        count = connection.execute("SELECT COUNT(*) FROM cupons").fetchone()[0]
        connection.close()
        self.assertTrue({"id", "valor", "ativo", "validade_texto", "loja", "expirado_em"}.issubset(columns))
        self.assertEqual(count, 1)

    def test_older_replay_does_not_overwrite_newer_facts_or_timestamp(self):
        ingest_message(self.db_path, "Cupom: CUPOMNAHORA30 do Mercado Livre 30% OFF", "A", 200)
        ingest_message(self.db_path, "Cupom: CUPOMNAHORA30 do Mercado Livre 40% OFF", "B", 300)
        ingest_message(self.db_path, "Cupom: CUPOMNAHORA30 do Mercado Livre 20% OFF", "C", 250)
        coupon = list_active(self.db_path)[0]
        self.assertEqual(coupon["percentual"], 40)
        self.assertEqual(coupon["capturado_em"], 300)

    def test_expiry_only_unknown_code_does_not_create_and_negation_is_ignored(self):
        result = ingest_message(self.db_path, "Cupom FANTASMA30 do Mercado Livre esgotou", "WhatsApp", 500)
        self.assertEqual(result["capturados"], 0)
        self.assertEqual(list_active(self.db_path), [])
        ingest_message(self.db_path, "Cupom: CUPOMNAHORA30 do Mercado Livre 30% OFF", "Canal", 600)
        result = ingest_message(self.db_path, "O cupom CUPOMNAHORA30 do Mercado Livre n?o esgotou", "Canal", 700)
        self.assertEqual(result["expirados"], 0)
        self.assertEqual(len(list_active(self.db_path)), 1)

    def test_brazilian_thousands_format(self):
        ingest_message(self.db_path, "Cupom: CUPOMNAHORA30 Compra minima: R$ 2.000", "Canal")
        self.assertEqual(list_active(self.db_path)[0]["compra_minima"], 2000)


if __name__ == "__main__":
    unittest.main()
