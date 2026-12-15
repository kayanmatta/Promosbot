import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import main
import telegram_lab as lab
from config import Settings
from models import Product
from storage import SeenStore


def item(i=1, title="SSD 500 GB", original=100, **kwargs):
    return Product("shopee", str(i), title, f"https://shopee.com.br/p/{i}", 50,
                   original_price=original, affiliate_url=f"https://shope.ee/test{i}",
                   rating=5, **kwargs)


class Preview(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(telegram_bot_token="fixture", telegram_chat_id="123456",
                                 shopee_feed_url="https://feed.invalid/data", send_interval_seconds=0)
        self.store = SeenStore(":memory:")
        self.addCleanup(self.store.close)
        output = redirect_stdout(io.StringIO())
        self.log = output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def preview(self, products, mode="promocoes", categories=()):
        return lab.prepare(main, self.store, products, self.settings, mode, categories)

    def test_limit_and_categories(self):
        self.settings.max_per_category_per_cycle = self.settings.max_posts_per_cycle = 20
        self.assertEqual(len(self.preview([item(i) for i in range(14)])), 10)
        self.assertFalse(self.preview([item()], categories={"games"}))
        self.assertEqual(len(self.preview([item()], categories={"hardware"})), 1)

    def test_discount_and_finds(self):
        find = item(title="Organizador modular para cozinha", original=None)
        self.assertFalse(self.preview([find]))
        self.assertEqual(len(self.preview([find], "achadinhos")), 1)
        self.assertEqual(len(self.preview([item(2), find], "hibrido")), 2)

    def test_duplicate_and_invalid(self):
        p = item(title="Organizador modular para cozinha")
        self.assertEqual(len(self.preview([p, p], "hibrido")), 1)
        self.assertFalse(self.preview([item(currency="USD"), item(2, unavailable=True)]))

    def test_diagnostics_do_not_infer_history(self):
        self.preview([item(), item(2, original=52)])
        output = self.log.getvalue()
        for text in ("0 observações", "Desconto anunciado 50.0%", "confiança heurística",
                     "Score comercial", "rejeitados 1", "abaixo do mínimo", "comissão não comprovada"):
            self.assertIn(text, output)

    def test_diagnostics_distinguish_sales_requirement(self):
        self.settings.require_sales_data = True
        self.assertFalse(self.preview([item()]))
        self.assertIn("vendas ausentes", self.log.getvalue())

    def test_preview_redacts_urls(self):
        self.settings.ranking_mode = "intelligent"
        self.assertEqual(len(self.preview([item()])), 1)
        self.assertNotIn("https://", self.log.getvalue())

    def test_unsafe_combination(self):
        with patch("argparse.ArgumentParser.error", side_effect=SystemExit), self.assertRaises(SystemExit):
            main.main(["--telegram-test", "--once"])

    def send(self, offers, replies, result=None):
        with patch("builtins.input", side_effect=replies), patch.object(lab.TelegramChannel, "send",
                return_value=result or lab.SendResult(True, message_id="42")) as send:
            counts = lab.deliver(main, self.store, offers, self.settings)
        return counts, send

    def test_confirmations_and_cooldown(self):
        p = item(image_url="https://img.susercontent.com/fixture")
        offers = self.preview([p])
        for replies in [["PRIVADO 999"], ["PRIVADO 123456","ENVIAR 2"]]:
            self.send(offers, replies)[1].assert_not_called()
        counts, send = self.send(offers, ["PRIVADO 123456","ENVIAR 1"])
        send.assert_called_once_with(offers[0].text, p.image_url)
        self.assertEqual(counts["confirmadas"], 1)
        self.assertFalse(self.preview([p]))

    def test_untracked_requires_separate_permission(self):
        p = item()
        p.affiliate_url = None
        self.assertFalse(self.preview([p]))
        self.settings.require_affiliate = False
        offers = self.preview([p])
        self.send(offers, ["PRIVADO 123456","ENVIAR 1"])[1].assert_not_called()
        self.send(offers, ["PRIVADO 123456","SEM COMISSAO","ENVIAR 1"])[1].assert_called_once()

    def test_ambiguous_response_stops_batch_and_blocks_repeat(self):
        counts, send = self.send(self.preview([item(),item(2)]), ["PRIVADO 123456","ENVIAR 2"],
                                 lab.SendResult(True))
        self.assertEqual(counts["incertas"], 1)
        send.assert_called_once()
        self.assertFalse(self.preview([item()]))
        self.assertEqual(self.store.conn.execute("SELECT state FROM delivery_queue").fetchone()[0],"UNKNOWN")

    def test_private_destination_only(self):
        self.settings.telegram_chat_id = "-123"
        with patch.object(Settings,"from_env",return_value=self.settings), patch.object(lab,"collect") as collect:
            self.assertEqual(main.main(["--telegram-test"]),2)
            collect.assert_not_called()

    def test_lab_database_conflict(self):
        self.settings.db_path = str(lab.LAB / "shopee.db")
        with self.assertRaises(ValueError):
            lab.lab_path(self.settings)

    def test_foreign_image_and_invalid_affiliate(self):
        self.assertIsNone(lab.image_for(item(image_url="https://shopee.com.br.invalid/img")))
        p = item()
        p.affiliate_url = "https://shope.ee.invalid/x"
        self.assertFalse(self.preview([p]))
