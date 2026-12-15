import io
import unittest
from contextlib import ExitStack, redirect_stdout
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
class LabCommand(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.settings = Settings(
            db_path=str(self.base / "principal.db"), shopee_feed_url="https://feed.invalid/csv",
            telegram_bot_token="test-secret", telegram_chat_id="123456", send_interval_seconds=0,
            search_queries=["ssd"], shopee_categories=[], shopee_exclude=[], whatsapp_enabled=True,
            ml_client_id="disabled", ml_client_secret="disabled", ml_refresh_token="disabled",
            generic_api_urls={"shopee": "https://disabled.invalid"})
        self.csv = (
            "itemid,title,price,sale_price,item_rating,global_category1,product_link,product_short_link,image_link\n"
            "1,SSD modular,100,50,5,Hardware,https://shopee.com.br/p/1,https://shope.ee/test1,https://img.susercontent.com/1\n"
            "2,SSD antigo,100,80,2,Hardware,https://shopee.com.br/p/2,,\n").encode()
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.output = io.StringIO()
        stack.enter_context(redirect_stdout(self.output))
        stack.enter_context(patch.object(lab,"LAB", self.base / "lab"))
        self.config = stack.enter_context(patch.object(Settings,"from_env",return_value=self.settings))
        self.fetch = stack.enter_context(patch("collectors._request",return_value=self.csv))
        self.send = stack.enter_context(patch.object(lab.TelegramChannel,"send",
                                                   return_value=lab.SendResult(True,message_id="9")))
        self.channels = stack.enter_context(patch.object(main,"build_channels",side_effect=AssertionError))
        self.sources = stack.enter_context(patch.object(main,"build_collectors",side_effect=AssertionError))

    def execute(self, *replies, args=()):
        with patch("builtins.input", side_effect=replies) as prompt:
            status = main.main(["--telegram-test", *args])
        self.assertFalse((self.base / "principal.db").exists())
        self.channels.assert_not_called()
        self.sources.assert_not_called()
        self.assertNotIn("test-secret", self.output.getvalue())
        self.assertNotIn(self.settings.shopee_feed_url, self.output.getvalue())
        return status, prompt.call_count

    def test_csv_to_telegram_and_repeat(self):
        self.assertEqual(self.execute("PRIVADO 123456","ENVIAR 1",
                         args=("--categories","hardware","--limit","1","--strategy","hibrido")), (0,2))
        self.config.assert_called_once_with(read_only=True)
        self.assertEqual(self.fetch.call_args.args[1], self.settings.shopee_feed_url)
        self.assertIn("https://shope.ee/test1", self.send.call_args.args[0])
        self.assertEqual(self.execute(), (0,0))
        self.send.assert_called_once()
        with SeenStore(str(lab.LAB / "shopee.db")) as store:
            self.assertEqual(store.conn.execute("PRAGMA user_version").fetchone()[0],8)
            self.assertEqual(store.conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0],1)
            self.assertEqual(store.conn.execute("SELECT state FROM delivery_queue").fetchone()[0],"SENT")
        for message in ("CSV repetido","2 linhas","confirmadas 1","nota abaixo","Tempo total"):
            self.assertIn(message,self.output.getvalue())

    def test_preview_cancelled_then_approved(self):
        self.assertEqual(self.execute(""),(0,1))
        self.send.assert_not_called()
        self.assertEqual(self.execute("PRIVADO 123456","ENVIAR 1"), (0,2))
        self.send.assert_called_once()

    def test_unknown_is_persistent(self):
        self.send.side_effect = TimeoutError("test-secret")
        self.assertEqual(self.execute("PRIVADO 123456","ENVIAR 1"), (1,2))
        self.assertEqual(self.execute(), (0,0))
        self.send.assert_called_once()
        self.assertIn("incertas 1",self.output.getvalue())
        self.assertIn("fila bloqueada",self.output.getvalue())

    def test_older_csv_does_not_override_new_price(self):
        self.assertEqual(self.execute(""),(0,1))
        self.fetch.return_value = self.csv.replace(b",100,50,",b",100,95,")
        self.assertEqual(self.execute(), (0,0))
        self.fetch.return_value = self.csv
        self.assertEqual(self.execute(), (0,0))
        self.assertIn("CSV anterior",self.output.getvalue())
        self.send.assert_not_called()

    def test_rate_limit_persists(self):
        self.send.return_value = lab.SendResult(False, retry_after=120)
        self.assertEqual(self.execute("PRIVADO 123456","ENVIAR 1"),(1,2))
        self.assertEqual(self.execute(),(0,0))
        self.assertIn("Telegram em pausa", self.output.getvalue())
        self.send.assert_called_once()

    def test_failure_reports_no_success(self):
        self.send.return_value = lab.SendResult(False, permanent=True)
        self.assertEqual(self.execute("PRIVADO 123456","ENVIAR 1"),(1,2))
        self.assertIn("confirmadas 0 • falhas 1",self.output.getvalue())

    def test_invalid_feed_never_uses_old_offers(self):
        self.assertEqual(self.execute(""), (0,1))
        self.fetch.side_effect = TimeoutError("test-secret")
        self.assertEqual(self.execute(), (1,0))
        self.send.assert_not_called()

    def test_bad_arguments_before_network(self):
        for args in (("--categories","typo"),("--categories",""),("--limit","11"),("--limit","0")):
            self.assertEqual(self.execute(args=args), (2,0))
        self.fetch.assert_not_called()
        self.send.assert_not_called()
