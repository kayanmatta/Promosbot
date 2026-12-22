from decimal import Decimal
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock

from kw_auto import (AutoConfig, Fila, Oferta, _gerar_link_proprio, avaliar_curadoria, cartao_da_oferta, marca_qualidade,
                     montar_mensagem, reais, score_qualidade)
from kw_ml_native import (Card, StopPilot, guard, parse_coupon,
                          parse_installment, parse_rating, select_new_link,
                          parse_sold, revalidate_card)


def oferta(**kw):
    base = dict(titulo="Fone Bluetooth JBL", url="https://www.mercadolivre.com.br/fone/p/MLB123",
                preco=199.90, preco_antigo=299.90, nota=4.8, vendidos=500,
                imagem="https://http2.mlstatic.com/a.jpg")
    base.update(kw)
    return Oferta(**base)


class FiltroTests(unittest.TestCase):
    def test_passa_no_filtro_do_pacote(self):
        self.assertIsNone(oferta().motivo_recusa(AutoConfig()))

    def test_sem_nota_ou_vendidos_fica_em_monitoramento(self):
        cfg = AutoConfig()
        for o in (oferta(nota=None), oferta(vendidos=None), oferta(nota=None, vendidos=None)):
            self.assertIsNone(o.motivo_recusa(cfg))
            self.assertEqual(avaliar_curadoria(o, cfg)["estado"], "monitorar")

    def test_desconto_minimo(self):
        self.assertEqual(oferta(preco=290.0).motivo_recusa(AutoConfig()),
                         "score_abaixo_de_55")


class MensagemTests(unittest.TestCase):
    def test_formato_whatsapp(self):
        o = oferta(link_afiliado="https://meli.la/abc123",
                   parcelamento="3x de R$ 66,63 sem juros")
        texto = montar_mensagem(o)
        self.assertIn("🚨 Fone Bluetooth JBL", texto)
        self.assertIn("~de R$ 299,90~", texto)
        self.assertIn("*por R$ 199,90*", texto)
        self.assertIn("3x de R$ 66,63 sem juros", texto)
        self.assertIn("https://meli.la/abc123", texto)

    def test_sem_link_nao_monta(self):
        with self.assertRaises(ValueError):
            montar_mensagem(oferta())

    def test_reais(self):
        self.assertEqual(reais(1234.5), "R$ 1.234,50")


class FilaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fila = Fila(Path(self.tmp.name) / "kw_auto.db")

    def tearDown(self):
        self.fila.fechar()
        self.tmp.cleanup()

    def test_dedup_pendente(self):
        self.assertTrue(self.fila.adicionar(oferta()))
        self.assertFalse(self.fila.adicionar(oferta()))
        self.assertEqual(len(self.fila.pendentes()), 1)

    def test_postada_so_volta_com_queda_ou_7_dias(self):
        agora = time.time()
        o = oferta()
        self.fila.adicionar(o, agora=agora)
        o.status = "postada"
        o.postada_em = agora
        self.fila.registrar_postagem(o, "postada", agora)
        self.fila.atualizar(o)
        self.assertFalse(self.fila.adicionar(oferta(), agora=agora + 3600))
        self.assertFalse(self.fila.adicionar(oferta(preco=170.0), agora=agora + 3600))
        # Queda de pelo menos 15% volta na hora.
        self.assertTrue(self.fila.adicionar(oferta(preco=169.90), agora=agora + 3600))

    def test_expira_fila_velha(self):
        agora = time.time()
        self.fila.adicionar(oferta(), agora=agora - 13 * 3600)
        self.assertEqual(self.fila.expirar_velhas(12, agora=agora), 1)
        self.assertEqual(self.fila.pendentes(), [])


class ParseTests(unittest.TestCase):
    def test_nota_vendidos_parcelamento(self):
        self.assertEqual(parse_rating("4,8"), 4.8)
        self.assertIsNone(parse_rating(""))
        self.assertEqual(parse_sold("+5mil vendidos"), 5000)
        self.assertEqual(parse_sold("", "Nota 4,8 | +100 vendidos"), 100)
        self.assertEqual(parse_installment("em 3x R$ 66,63 sem juros"),
                         "3x de R$ 66,63 sem juros")


class RevalidacaoTests(unittest.TestCase):
    def _pagina(self, atual, anterior=None):
        page = Mock()
        page.url = "https://www.mercadolivre.com.br/fone/p/MLB123"
        page.goto.return_value.status = 200
        page.locator.return_value.count.return_value = 0
        page.evaluate.return_value = {"current": atual, "previous": anterior}
        return page

    def _cartao(self):
        return Card("Fone", "https://www.mercadolivre.com.br/fone/p/MLB123",
                    "catalog", Decimal("199.90"), Decimal("299.90"), None, "Fones")

    def test_preco_confirmado(self):
        page = self._pagina({"fraction": "199", "cents": "90"},
                            {"fraction": "299", "cents": "90"})
        conf = revalidate_card(page, self._cartao())
        self.assertTrue(conf["ok"])
        self.assertEqual(conf["price"], Decimal("199.90"))

    def test_preco_subiu_nao_posta(self):
        page = self._pagina({"fraction": "249", "cents": "90"})
        conf = revalidate_card(page, self._cartao())
        self.assertFalse(conf["ok"])
        self.assertEqual(conf["reason"], "preco_subiu")

    def test_preco_ilegivel_nao_posta(self):
        page = self._pagina(None)
        conf = revalidate_card(page, self._cartao())
        self.assertFalse(conf["ok"])
        self.assertEqual(conf["reason"], "preco_nao_confirmado")


class GuardTests(unittest.TestCase):
    def _pagina(self, info):
        page = Mock()
        page.url = "https://www.mercadolivre.com.br/ofertas"
        page.evaluate.return_value = info
        return page

    def test_captcha_oculto_nao_trava(self):
        page = self._pagina({"captcha_visivel": False, "senha_visivel": False,
                             "frase_verificacao": False})
        guard(page)  # elemento oculto na pagina normal nao e verificacao

    def test_captcha_visivel_para(self):
        page = self._pagina({"captcha_visivel": True, "senha_visivel": False,
                             "frase_verificacao": False})
        with self.assertRaises(StopPilot):
            guard(page)


class QualidadeTests(unittest.TestCase):
    def _oferta(self, titulo, nota=4.8, vendidos=1000):
        return Oferta(titulo=titulo, url="https://www.mercadolivre.com.br/x/p/MLB1",
                      preco=100.0, preco_antigo=200.0, nota=nota, vendidos=vendidos)

    def test_marca_qualidade(self):
        self.assertEqual(marca_qualidade("Fone Soundcore by Anker P20i"), "anker")
        self.assertIsNone(marca_qualidade("Fone Bluetooth Tws Generico"))
        self.assertIsNone(marca_qualidade("Fone Compativel com Samsung Galaxy"))

    def test_generico_recusado_marca_aceita(self):
        cfg = AutoConfig()
        self.assertEqual(self._oferta("Fone Bluetooth Generico").motivo_recusa(cfg),
                         "sem_marca_qualidade")
        self.assertIsNone(self._oferta("Fone JBL Tune 510").motivo_recusa(cfg))
        excepcional = self._oferta("Fone Generico Top", nota=4.9, vendidos=50000)
        self.assertEqual(excepcional.motivo_recusa(cfg), "acessorio_generico_bloqueado")

    def test_score_marca_na_frente(self):
        marca = self._oferta("Headphone Philips Bluetooth")
        generico = self._oferta("Headphone Bluetooth Generico")
        self.assertGreater(score_qualidade(marca), score_qualidade(generico))

    def test_cupom_na_mensagem(self):
        oferta = self._oferta("Fone JBL Tune")
        oferta.link_afiliado = "https://meli.la/abc123"
        oferta.cupom = "BOASFESTAS"
        self.assertIn("Use o cupom *BOASFESTAS* no carrinho", montar_mensagem(oferta))


class CupomELinkCurtoTests(unittest.TestCase):
    def test_parse_coupon(self):
        self.assertEqual(parse_coupon("Use o cupom BOASFESTAS"), "BOASFESTAS")
        self.assertEqual(parse_coupon("Cupom: PROMO10"), "PROMO10")
        self.assertIsNone(parse_coupon("cupom de desconto de 15% OFF"))
        self.assertIsNone(parse_coupon("cupom aplicado no carrinho"))
        self.assertIsNone(parse_coupon("OFERTA R$ 3 OFF CUPOM AFILIADO"))
        self.assertEqual(parse_coupon("Cupom Afiliado | Use o cupom PROMO10"), "PROMO10")

    def test_prefere_link_curto(self):
        curto = "https://meli.la/1AbC2dE"
        resultado = select_new_link([], [curto], "conta", "123")
        self.assertEqual(resultado["link_candidato"], curto)

    def test_gerador_usa_card_imutavel(self):
        o = oferta()
        card = cartao_da_oferta(o)
        gerador = Mock(return_value={"link_candidato": "https://meli.la/1AbC2dE",
                                     "etiqueta_conferida": True})
        link = _gerar_link_proprio(None, Mock(), o, card, lambda *_: None,
                                  gerador, StopPilot)
        self.assertEqual(link, "https://meli.la/1AbC2dE")
        self.assertEqual(gerador.call_args.args[1].url, card.url)


if __name__ == "__main__":
    unittest.main()
