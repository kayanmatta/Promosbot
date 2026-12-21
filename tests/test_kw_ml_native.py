from decimal import Decimal
import unittest
from unittest.mock import Mock, patch

from config import Settings
from kw_ml_native import (Card, StopPilot, GENERATOR, cards_from_rows, generate_candidate,
                          native_url, price, preview_card, run, scan, select_new_link)

URL = "https://www.mercadolivre.com.br/fone/p/MLB123456"
SOCIAL = ("https://www.mercadolivre.com.br/social/testaccount?"
          "matt_word=testaccount&matt_tool=12345&forceInApp=true&ref=ABCDEF123456%2B%2F%3D")
OTHER = SOCIAL.replace("testaccount", "other")
SETTINGS = Settings(ml_matt_word="testaccount", ml_matt_tool="12345")

def row(title="Fone Bluetooth JBL sem fio", url=URL, fraction="199"):
    return {"title":title, "url":url, "current":{"fraction":fraction,"cents":"90"},
            "previous":{"fraction":"299","cents":""},
            "image":"https://http2.mlstatic.com/a.jpg"}

class NativeTests(unittest.TestCase):
    def test_price(self):
        self.assertEqual(price({"fraction":"1.299","cents":"90"}), Decimal("1299.90"))
        for bad in ("12x de 99", "1,99", "9.99", "0"):
            self.assertIsNone(price({"fraction":bad, "cents":""}))
        self.assertIsNone(price({"fraction":"99","cents":"9"}))

    def test_url(self):
        self.assertEqual(native_url(URL+"?matt_word=third#reco_client=home"), (URL,"catalog"))
        self.assertIn("variation=123",native_url(URL+"?variation=123")[0])
        with self.assertRaises(ValueError):
            native_url(URL+"#seller=123")
        with self.assertRaises(ValueError):
            native_url("https://bad.net/p/MLB123")
        self.assertEqual(native_url("https://www.mercadolivre.com.br/up/MLBU123")[1],"user_product")
        with self.assertRaises(ValueError):
            native_url("https://www.mercadolivre.com.br/up/MLBU123?redirect=x")

    def test_cards(self):
        cards, counts = cards_from_rows([row(),row(),row("Console PlayStation 4", URL+"7")],SETTINGS)
        self.assertEqual(len(cards),1)
        self.assertEqual(counts["fora_curadoria"],1)
        self.assertEqual(preview_card(cards[0])["estado"],"cartao_nao_revalidado")
        self.assertEqual(preview_card(cards[0])["preco_exibido"],"199.90")

    def test_conflict(self):
        cards, counts = cards_from_rows([row(),row(fraction="100")],SETTINGS)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0].price, Decimal("100.90"))
        self.assertEqual(counts["conflitos"],1)

    def test_no_explicit_price(self):
        item = row()
        item["current"] = None
        cards,_ = cards_from_rows([item],SETTINGS)
        self.assertIsNone(cards[0].price)
        self.assertIsNone(cards[0].previous)

    def test_social_complete(self):
        result=select_new_link([],["resultado: "+SOCIAL],"testaccount","12345")
        self.assertEqual(result["link_candidato"],SOCIAL)
        self.assertTrue(result["etiqueta_conferida"])

    def test_stale_ambiguous_wrong_tag(self):
        for before, after in (([SOCIAL],[SOCIAL]), ([],[SOCIAL,OTHER]), ([],[OTHER])):
            self.assertIsNone(select_new_link(before,after,"testaccount","12345"))

    def test_short_is_not_confirmed(self):
        self.assertFalse(select_new_link([],["https://meli.la/abcd"],"testaccount","12345")["etiqueta_conferida"])

    def test_requires_authorization(self):
        with self.assertRaises(StopPilot):
            run(SETTINGS)

    def test_generator_mock(self):
        page = Mock()
        page.url = GENERATOR
        page.goto.return_value.status=200
        field=Mock()
        field.count.return_value=1
        no=Mock()
        no.count.return_value=0
        page.locator.side_effect=lambda s: field if s=="textarea:visible" else no
        button=Mock()
        button.count.return_value=1
        button.is_visible.return_value=True
        radio=Mock()
        radio.count.return_value=0
        page.get_by_role.side_effect=lambda role, **kwargs: button if role == "button" else radio
        sem_verificacao={"captcha_visivel":False,"senha_visivel":False,"frase_verificacao":False}
        page.evaluate.side_effect=[sem_verificacao,sem_verificacao,[],sem_verificacao,[SOCIAL]]
        card=Card("Fone", URL, "catalog", Decimal("199"), None,None,"Fones sem fio")
        result=generate_candidate(page,card,SETTINGS)
        self.assertEqual(result["link_candidato"],SOCIAL)
        self.assertFalse(result["atribuicao_confirmada"])
        self.assertFalse(result["publicacao"])
        field.fill.assert_called_once_with(URL)
        button.click.assert_called_once()

    def test_block(self):
        page=Mock()
        page.goto.return_value.status=429
        with self.assertRaisesRegex(StopPilot,"429"):
            scan(page,SETTINGS)
        page.evaluate.assert_not_called()

    def test_native_dispatch(self):
        from kw_production import main
        with patch("kw_ml_native.cli", return_value=0) as cli:
            self.assertEqual(main(["native","--authorized"]),0)
            cli.assert_called_once()

class RatingSoldTests(unittest.TestCase):
    def test_rating_contextos(self):
        from kw_ml_native import parse_rating, parse_sold
        self.assertEqual(parse_rating("4,8"), 4.8)
        self.assertEqual(parse_rating("", "Fone 4,8 (1.234) R$ 99,90"), 4.8)
        self.assertEqual(parse_rating("Avaliação 4.7 de 5. 321 opiniões"), 4.7)
        self.assertIsNone(parse_rating("", "Produto R$ 1.299,90 em 10x 30% OFF"))
        self.assertIsNone(parse_rating("", "Garrafa 1,5L por R$ 49,90"))
        self.assertEqual(parse_sold("+100 vendidos"), 100)
        self.assertEqual(parse_sold("Mais de 5 mil vendidos"), 5000)
