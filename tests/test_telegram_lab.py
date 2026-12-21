import argparse
import csv
import io
import json
import socket
import ssl
import unittest
import urllib.error
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from unittest.mock import patch
from urllib.parse import parse_qs

import main
import telegram_lab as lab
from collection_budget import Exhausted
from collectors import CollectorError
from config import Settings
from limits import Limits
from models import Product
from outbound import BlockedURL
from storage import SeenStore
from utils import HttpError


def item(i=1, title="SSD 500 GB", original=100, **kwargs):
    return Product("shopee", str(i), title, f"https://shopee.com.br/p/{i}", 50,
                   original_price=original, affiliate_url=f"https://shope.ee/test{i}",
                   rating=5, **kwargs)


class TelegramMocks(unittest.TestCase):
    def setUp(self):
        self.chat = {"id": 123456, "type": "private"}
        self.bot = {"id": 7654321, "is_bot": True}
        self.member = {"user": dict(self.bot), "status": "administrator"}
        patcher = patch.object(lab, "open_url", side_effect=self.respond)
        self.lookup = patcher.start()
        self.addCleanup(patcher.stop)

    def respond(self, request, **options):
        results = {"getChat": self.chat, "getMe": self.bot, "getChatMember": self.member}
        method = request.full_url.rsplit("/", 1)[-1]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(options["retries"], 1)
        return json.dumps({"ok": True, "result": results[method]}).encode()


class Preview(TelegramMocks):
    def setUp(self):
        super().setUp()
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

    def test_test_setting_does_not_change_production(self):
        settings = Settings.from_env(environ={"TELEGRAM_CHAT_ID":"123456","TELEGRAM_TEST_CHAT_ID":"-987654",
                                              "TELEGRAM_BOT_TOKEN":"fixture"}, dotenv=None)
        self.assertEqual(settings.telegram_chat_id, "123456")
        self.assertEqual(settings.telegram_test_chat_id, "-987654")
        self.assertEqual(settings.channel_names(), ["telegram"])

    def test_implicit_destination_must_be_private(self):
        self.settings.telegram_chat_id = "-123"
        with patch.object(Settings,"from_env",return_value=self.settings), patch.object(lab,"collect") as collect:
            self.assertEqual(archived_lab(),2)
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


def archived_lab(args=()):
    # A rota CSV foi retirada do CLI. Preservar os testes isolados do laboratório.
    parser = argparse.ArgumentParser()
    parser.add_argument("--strategy")
    parser.add_argument("--categories")
    parser.add_argument("--limit",type=int)
    parser.add_argument("--admission-preview",action="store_true")
    return lab.run(main,parser.parse_args(args))


class LabCommand(TelegramMocks):
    def setUp(self):
        super().setUp()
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
            status = archived_lab(args)
        self.assertFalse((self.base / "principal.db").exists())
        self.channels.assert_not_called()
        self.sources.assert_not_called()
        self.assertNotIn("test-secret", self.output.getvalue())
        if self.settings.shopee_feed_url:
            self.assertNotIn(self.settings.shopee_feed_url, self.output.getvalue())
        return status, prompt.call_count

    def group(self, kind="group", target=-987654):
        self.settings.telegram_test_chat_id = str(target)
        self.chat = {"type": kind, "id": target}

    def test_group_and_private_have_independent_cooldowns(self):
        self.assertEqual(self.execute("PRIVADO 123456","ENVIAR 1"), (0,2))
        self.group()
        self.assertEqual(self.execute("GRUPO -987654","ENVIAR 1"), (0,2))
        self.assertEqual(self.execute(), (0,0))
        self.assertEqual(self.send.call_count,2)
        self.assertEqual(self.settings.telegram_chat_id, "123456")
        self.assertIn(b"chat_id=-987654",self.lookup.call_args.args[0].data)
        self.assertIn(b"user_id=7654321",self.lookup.call_args.args[0].data)
        self.assertNotIn("-987654", self.output.getvalue())
        with SeenStore(str(lab.LAB / "shopee.db")) as store:
            self.assertEqual(store.conn.execute("SELECT COUNT(DISTINCT channel) FROM deliveries").fetchone()[0],2)
            self.assertEqual(store.conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0],1)

    def test_supergroup_without_production_destination(self):
        self.settings.telegram_chat_id = ""
        self.group("supergroup",-1009876543210)
        with patch.object(lab, "TelegramChannel") as channel:
            channel.return_value.send.return_value = lab.SendResult(True,message_id="5")
            self.assertEqual(self.execute("SUPERGRUPO -1009876543210","ENVIAR 1"), (0,2))
            self.assertEqual(channel.call_args.args[1], "-1009876543210")
            channel.return_value.send.assert_called_once()

    def test_explicit_private_overrides_production(self):
        self.settings.telegram_chat_id = "-777"
        self.settings.telegram_test_chat_id = "123456"
        self.assertEqual(self.execute("PRIVADO 123456","ENVIAR 1"), (0,2))
        self.assertEqual(self.lookup.call_count,1)

    def test_uncertain_group_delivery_does_not_repeat_or_block_private(self):
        self.group()
        self.send.return_value = lab.SendResult(False, uncertain=True)
        self.assertEqual(self.execute("GRUPO -987654", "ENVIAR 1"), (1, 2))
        self.assertEqual(self.execute(), (0, 0))
        self.send.assert_called_once()
        self.settings.telegram_test_chat_id = ""
        self.chat = {"id": 123456, "type": "private"}
        self.send.return_value = lab.SendResult(True, message_id="10")
        self.assertEqual(self.execute("PRIVADO 123456", "ENVIAR 1"), (0, 2))

    def test_group_must_confirm_id_type_and_quantity(self):
        self.group()
        for replies in [("GRUPO 987654",), ("GRUPO -654",), ("PRIVADO 123456",),
                        ("GRUPO -987654","ENVIAR 2")]:
            self.assertEqual(self.execute(*replies), (0,len(replies)))
        self.send.assert_not_called()

    def test_channel_form_transport_for_authorized_admin_with_photo(self):
        from tests.test_outbound import Reply
        from utils import open_url

        self.group("channel", -100111222333)
        self.chat["permissions"] = {"can_send_messages": False, "can_send_photos": False}
        self.member["can_post_messages"] = True
        self.lookup.side_effect = open_url
        responses = [Reply(content=json.dumps({"ok": True, "result": result}).encode())
                     for result in (self.chat, self.bot, self.member)]
        with patch("outbound._addresses", return_value=[]), patch("outbound._exchange", side_effect=responses) as wire:
            status = self.execute("CANAL -100111222333", "ENVIAR 1")
        self.assertEqual(status, (0, 2))
        self.assertEqual(len(wire.call_args_list), 3)
        expected = [("getChat", {"chat_id": ["-100111222333"]}), ("getMe", {}),
                    ("getChatMember", {"chat_id": ["-100111222333"], "user_id": ["7654321"]})]
        for call, (method, fields) in zip(wire.call_args_list, expected):
            self.assertTrue(call.args[0].path.endswith("/" + method))
            self.assertEqual(call.args[4], "POST")
            headers = {k.lower(): v for k, v in call.args[5].items()}
            self.assertEqual(headers.get("content-type"), "application/x-www-form-urlencoded")
            self.assertEqual(parse_qs(call.args[6].decode()), fields)
        self.assertEqual(self.send.call_args.args[1], "https://img.susercontent.com/1")

    def test_channel_text_needs_only_post_right(self):
        self.group("channel", -100111222333)
        self.member.update(can_post_messages=True, can_send_messages=False, can_send_photos=False)
        self.fetch.return_value = self.csv.replace(b"https://img.susercontent.com/1", b"")
        self.assertEqual(self.execute("CANAL -100111222333", "ENVIAR 1"), (0, 2))
        self.assertIsNone(self.send.call_args.args[1])
        self.assertIn("TELEGRAM_TEST_CHAT_ID", self.output.getvalue())

    def test_group_text_does_not_require_photo_permission(self):
        self.group()
        self.member["status"] = "member"
        self.chat["permissions"] = {"can_send_messages": True, "can_send_photos": False}
        self.assertEqual(self.execute(), (1, 0))
        self.assertIn("getChat • can_send_photos negado", self.output.getvalue())
        self.fetch.return_value = self.csv.replace(b"https://img.susercontent.com/1", b"")
        self.assertEqual(self.execute("GRUPO -987654", "ENVIAR 1"), (0, 2))
        self.send.assert_called_once()

    def test_channel_suspension_details_without_raw_data(self):
        self.group("channel", -100111222333)
        self.member["status"] = "member"
        self.assert_safe_failure("getChatMember • Canal exige bot administrador")
        self.member["status"] = "administrator"
        self.assert_safe_failure("getChatMember • can_post_messages ausente")
        self.member["can_post_messages"] = False
        self.assert_safe_failure("getChatMember • can_post_messages negado")
        self.member["user"] = {"id": 42, "is_bot": True}
        self.assert_safe_failure("getChatMember • Identidade do membro")
        self.bot["is_bot"] = False
        self.assert_safe_failure("getMe • Identidade do bot")
        self.chat["type"] = "leak-canary"
        self.assert_safe_failure("getChat • Tipo de conversa")
        self.chat["id"] = 42
        self.assert_safe_failure("getChat • ID divergente")

    def test_lookup_failures_identify_method_without_response_details(self):
        self.group("channel", -100111222333)
        chat = json.dumps({"ok": True, "result": self.chat}).encode()
        bot = json.dumps({"ok": True, "result": self.bot}).encode()
        self.lookup.side_effect = [
            TimeoutError("leak-canary"), b"leak-canary", chat, HttpError(401, "leak-canary"),
            chat, bot, b'{"ok":false,"error_code":403,"description":"leak-canary"}',
            chat, bot, b'{"ok":true,"result":"leak-canary"}',
            chat, bot, b'{"ok":false,"error_code":429,"parameters":{"retry_after":90}}',
        ]
        for detail in ("getChat • Tempo esgotado", "getChat • Resposta JSON",
                       "getMe • código 401", "getChatMember • código 403",
                       "getChatMember • Resultado ausente", "getChatMember • código 429"):
            self.assert_safe_failure(detail)
        self.assertEqual(self.execute(), (0, 0))
        self.assertIn("Telegram em pausa", self.output.getvalue())
        self.send.assert_not_called()

    def test_channel_requires_explicit_post_right(self):
        self.group("channel",-100111222333)
        for value in [False, None, 1]:
            self.member["can_post_messages"] = value
            self.assertEqual(self.execute(), (1,0))
        self.send.assert_not_called()
        self.member["can_post_messages"] = True
        self.assertEqual(self.execute("CANAL -100111222333","ENVIAR 1"), (0,2))

    def test_group_member_requires_text_and_photo_rights(self):
        self.group()
        self.member["status"] = "member"
        for permissions in [{},{"can_send_messages":True},{"can_send_photos":True}]:
            self.chat["permissions"] = permissions
            self.assertEqual(self.execute(), (1,0))
        self.send.assert_not_called()
        self.chat["permissions"] = {"can_send_messages":True,"can_send_photos":True}
        self.assertEqual(self.execute("GRUPO -987654","ENVIAR 1"), (0,2))

    def test_group_mismatched_identity_and_missing_permissions_fail_closed(self):
        self.group()
        for status in ["left","kicked","restricted",None]:
            self.member["status"] = status
            self.assertEqual(self.execute(), (1,0))
        self.member.update(status="administrator",user={"id":5,"is_bot":True})
        self.assertEqual(self.execute(), (1,0))
        self.member["user"] = self.bot
        self.chat["type"] = "private"
        self.assertEqual(self.execute(), (1,0))
        self.chat.update(type="group",id=-555)
        self.assertEqual(self.execute(), (1,0))
        self.send.assert_not_called()

    def test_failed_lookup_never_claims_or_falls_back(self):
        self.group()
        self.lookup.side_effect = [TimeoutError("test-secret"), b"not-json", b'{"ok":false}']
        for _ in range(3):
            self.assertEqual(self.execute(), (1,0))
        with SeenStore(str(lab.LAB / "shopee.db")) as store:
            self.assertEqual(store.conn.execute("SELECT count(*) FROM delivery_queue").fetchone()[0],0)
        self.send.assert_not_called()

    def test_invalid_explicit_test_id_never_falls_back(self):
        for target in ("-0", "0", "-01", "@group", "1.5", "-4503599627370496"):
            self.settings.telegram_test_chat_id = target
            self.assertEqual(self.execute(),(2,0))
        self.fetch.assert_not_called()
        self.lookup.assert_not_called()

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

    def test_admission_preview_never_contacts_telegram(self):
        with patch.object(lab, "deliver") as deliver:
            self.assertEqual(self.execute(args=("--admission-preview", "--strategy", "hibrido")), (0, 0))
            deliver.assert_not_called()
        self.send.assert_not_called()
        self.lookup.assert_not_called()
        self.fetch.assert_called_once()
        self.assertIn("atual 1 • proposta 0", self.output.getvalue())
        for label in ("Funil CSV achadinhos", "Decisões promocoes", "Motivos por decisão",
                      "Antes da diversidade", "Depois da diversidade"):
            self.assertIn(label, self.output.getvalue())

    def test_thematic_reasons(self):
        self.fetch.return_value = self.csv.replace(b"SSD modular", b"Organizador modular")
        self.assertEqual(self.execute(args=("--admission-preview", "--strategy", "achadinhos")), (0, 0))
        self.assertIn("REVIEW achadinhos", self.output.getvalue())
        self.assertNotIn("fora da descoberta de promo", self.output.getvalue())

    def test_bounded_review_examples(self):
        self.fetch.return_value = self.csv.replace(b"SSD modular", b"SSD T90 480GB")
        self.assertEqual(self.execute(args=("--admission-preview",)), (0, 0))
        self.assertIn("REVIEW promocoes", self.output.getvalue())
        self.assertIn("identificador textual T90", self.output.getvalue())
        self.assertIn("sem volume confirmado", self.output.getvalue())
        self.lookup.assert_not_called()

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

    def assert_safe_failure(self, expected, status=1):
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(self.execute(args=("--strategy", "hibrido", "--limit", "1")), (status, 0))
        output = self.output.getvalue() + errors.getvalue()
        self.assertIn(expected, output)
        for secret in ("test-secret", "private.invalid", "leak-canary", "signature=", "https://", "123456"):
            self.assertNotIn(secret, output)
        self.send.assert_not_called()
        self.output.seek(0)
        self.output.truncate()

    def test_http_diagnostics(self):
        for code, hint in [(401, "autenticação"), (403, "acesso negado"), (404, "endereço não encontrado"),
                           (429, "limite"), (503, "indisponível"), (400, "requisição")]:
            with self.subTest(code=code):
                self.fetch.side_effect = HttpError(code, "leak-canary")
                self.assert_safe_failure(f"HTTP {code} • {hint}")

    def test_network_diagnostics(self):
        private = "https://private.invalid/?signature=leak-canary"
        for failure, hint in [(TimeoutError(private), "Tempo esgotado"),
                              (urllib.error.URLError(TimeoutError(private)), "Tempo esgotado"),
                              (socket.gaierror(private), "DNS"),
                              (ssl.SSLError(private), "TLS"),
                              (ConnectionResetError(private), "conexão"),
                              (BlockedURL(), "segurança"),
                              (Exhausted(private), "Orçamento"),
                              (CollectorError(private, reason="csv_timeout"), "COLLECT_SECONDS"),
                              (csv.Error(private), "processamento do CSV"),
                              (CollectorError(private), "não classificada")]:
            with self.subTest(kind=type(failure).__name__):
                self.fetch.side_effect = failure
                self.assert_safe_failure(hint)

    def test_invalid_content_diagnostics(self):
        for raw, hint in [(b"<html>leak-canary</html>", "Cabeçalho"),
                          (b"title,price,product_link\n", "sem linhas"),
                          (b"", "vazio"),
                          (b"\xffleak-canary", "UTF-8"),
                          (b"\x1f\x8b", "compactado"),
                          (b'title,price,product_link\n"leak-canary', "processamento do CSV")]:
            with self.subTest(hint=hint):
                self.fetch.return_value = raw
                self.assert_safe_failure(hint)

    def test_missing_config_fails_before_fetch(self):
        self.settings.shopee_feed_url = ""
        self.assert_safe_failure("Configuração ausente", 2)
        self.settings.shopee_feed_url = "http://private.invalid/?signature=leak-canary"
        self.assert_safe_failure("SHOPEE_FEED_URL", 2)
        self.fetch.assert_not_called()

    def test_size_limit_is_not_a_csv_error(self):
        self.settings.downloads = Limits(feed_bytes=32)
        self.assert_safe_failure("DOWNLOAD_FEED_BYTES")

    def test_transport_does_not_echo_http_body_or_redirect(self):
        from tests.test_outbound import Reply

        self.settings.shopee_feed_url = "https://private.invalid/?signature=leak-canary"
        self.fetch.side_effect = lambda source, url: source._fetch(url)
        for code, hint in [(401, "HTTP 401"), (302, "Redirecionamento bloqueado")]:
            with self.subTest(code=code), patch("outbound._addresses", return_value=[]), \
                    patch("outbound._exchange") as exchange:
                response = Reply("http://private.invalid/?signature=leak-canary", b"test-secret leak-canary")
                response.status = code
                exchange.return_value.__enter__.return_value = response
                self.assert_safe_failure(hint)
                exchange.assert_called_once()

    def test_invalid_settings_are_not_echoed(self):
        self.settings.shopee_feed_url = "https://private.invalid/?signature=leak-canary"
        self.settings.sort_by = "leak-canary"
        self.assert_safe_failure("SORT_BY", 2)
        self.settings.sort_by = "score"
        self.settings.shopee_feed_url = "https://user:leak-canary@private.invalid"
        self.assert_safe_failure("SHOPEE_FEED_URL", 2)
        self.config.side_effect = PermissionError("leak-canary")
        self.assert_safe_failure("configuração", 2)
        self.fetch.assert_not_called()

    def test_bad_arguments_before_network(self):
        for args in (("--categories","typo"),("--categories",""),("--limit","11"),("--limit","0")):
            self.assertEqual(self.execute(args=args), (2,0))
        self.fetch.assert_not_called()
        self.send.assert_not_called()
