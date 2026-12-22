"""Hub de afiliados como fonte: etiqueta Cupom Afiliado, ganhos extras,
rodizio de filtros, integracao na esteira e frase honesta sem codigo.
So fakes (sem conta real, sem rede)."""
from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import kw_ml_native
from kw_auto import (AutoConfig, Fila, Oferta, _buscar_hub, _buscar_ml, montar_mensagem,
                     oferta_do_cartao, score_qualidade)
from kw_ml_native import (StopPilot, _clicar_texto_exato, _buscar_no_hub, cards_from_rows, filtros_hub_da_rodada,
                          parse_affiliate_coupon, parse_extra_earnings,
                          parse_official_store)


class SettingsFake:
    def secrets(self):
        return []


def linha_hub(titulo="Fone Bluetooth JBL Tune 530BT", url=None, badge="",
              card_text=None):
    return {
        "url": url or "https://www.mercadolivre.com.br/fone-jbl/p/MLB111",
        "title": titulo,
        "current": {"fraction": "239", "cents": "00"},
        "previous": {"fraction": "399", "cents": "00"},
        "image": "",
        "rating_text": "4,8",
        "sold_text": "+1000 vendidos",
        "coupon_text": "",
        "badge_text": badge,
        "card_text": card_text if card_text is not None else
        f"{titulo} R$ 399 R$ 239 40% OFF 4,8 +1000 vendidos {badge}",
    }


class ParseHubTests(unittest.TestCase):
    def test_etiqueta_cupom_afiliado(self):
        self.assertEqual(parse_affiliate_coupon("Cupom Afiliado"),
                         (True, "Cupom Afiliado"))
        self.assertTrue(parse_affiliate_coupon(
            "R$ 239 Cupom Afiliado Compartilhar")[0])

    def test_cupom_generico_nao_e_etiqueta(self):
        self.assertEqual(parse_affiliate_coupon("Cupom de desconto"),
                         (False, None))
        self.assertEqual(parse_affiliate_coupon(""), (False, None))
        self.assertEqual(parse_affiliate_coupon(None), (False, None))

    def test_ganhos_extras_formatos(self):
        self.assertEqual(parse_extra_earnings("Ganhos extras 12%"), 12.0)
        self.assertEqual(parse_extra_earnings("+16% de ganhos"), 16.0)
        self.assertEqual(parse_extra_earnings("21% extras"), 21.0)
        self.assertEqual(parse_extra_earnings("Ganhos extras de 7,5%"), 7.5)
        self.assertIsNone(parse_extra_earnings("GANHOS 5%"))

    def test_desconto_do_produto_nao_e_ganho(self):
        self.assertIsNone(parse_extra_earnings("40% OFF"))
        self.assertIsNone(parse_extra_earnings("R$ 239 40% de desconto"))

    def test_loja_oficial(self):
        self.assertTrue(parse_official_store("Loja oficial JBL"))
        self.assertFalse(parse_official_store("Vendido por loja parceira"))


class CartaoHubTests(unittest.TestCase):
    def test_cartao_com_etiqueta_ganhos_e_loja_oficial(self):
        rows = [linha_hub(badge="Cupom Afiliado | Ganhos extras 16% | "
                                "Loja oficial")]
        cartoes, _ = cards_from_rows(rows, SettingsFake(), limit=10)
        self.assertEqual(len(cartoes), 1)
        c = cartoes[0]
        self.assertTrue(c.affiliate_coupon)
        self.assertEqual(c.extra_earnings_pct, 16.0)
        self.assertTrue(c.official_store)
        # Etiqueta nao vira codigo inventado.
        self.assertIsNone(c.coupon)

    def test_cartao_sem_etiqueta(self):
        cartoes, _ = cards_from_rows([linha_hub()], SettingsFake(), limit=10)
        self.assertFalse(cartoes[0].affiliate_coupon)
        self.assertIsNone(cartoes[0].extra_earnings_pct)

    def test_oferta_guarda_flag_e_score_sobe(self):
        rows = [linha_hub(badge="Cupom Afiliado | Ganhos extras 20%")]
        cartoes, _ = cards_from_rows(rows, SettingsFake(), limit=10)
        com = oferta_do_cartao(cartoes[0], fonte_hub="ganhos_extras")
        sem = Oferta(titulo=com.titulo, url=com.url, preco=com.preco,
                     preco_antigo=com.preco_antigo, nota=com.nota,
                     vendidos=com.vendidos)
        self.assertTrue(com.cupom_afiliado)
        self.assertEqual(com.fonte_hub, "ganhos_extras")
        # Curadoria nova: cupom/ganhos valem ate 5 pts e confirmacao
        # de fonte ate 5; nada de bonus solto de 61 pontos.
        diferenca = score_qualidade(com) - score_qualidade(sem)
        self.assertGreater(diferenca, 0)
        self.assertLessEqual(diferenca, 10.0)


class RodizioFiltrosTests(unittest.TestCase):
    def test_rodada_avanca_filtros(self):
        r0 = [c for c, _ in filtros_hub_da_rodada(0)]
        r1 = [c for c, _ in filtros_hub_da_rodada(1)]
        r2 = [c for c, _ in filtros_hub_da_rodada(2)]
        self.assertEqual(r0, ["mais_vendidos", "ganhos_extras"])
        self.assertNotEqual(r0, r1)
        self.assertNotEqual(r1, r2)
        self.assertEqual([c for c, _ in filtros_hub_da_rodada(3)], r0)


class MensagemHubTests(unittest.TestCase):
    def _oferta(self, **kw):
        base = dict(titulo="Fone Bluetooth JBL Tune",
                    url="https://www.mercadolivre.com.br/fone/p/MLB1",
                    preco=239.0, preco_antigo=399.0,
                    link_afiliado="https://meli.la/abc123")
        base.update(kw)
        return Oferta(**base)

    def test_etiqueta_sem_codigo_sem_link_direto_nao_anuncia(self):
        # Formato aprovado: ativacao so com link direto; etiqueta do
        # hub sem codigo/link nao vira linha de cupom.
        texto = montar_mensagem(self._oferta(cupom_afiliado=True))
        self.assertNotIn("Cupom", texto)

    def test_codigo_descoberto_tem_prioridade_sobre_frase(self):
        texto = montar_mensagem(self._oferta(cupom_afiliado=True,
                                             cupom="BOM25"))
        self.assertIn("Use o cupom *BOM25* no carrinho", texto)
        self.assertNotIn("confira o desconto no anúncio", texto)

    def test_sem_etiqueta_sem_linha_de_cupom(self):
        texto = montar_mensagem(self._oferta())
        self.assertNotIn("Cupom Afiliado", texto)


class IntegracaoEsteiraTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"
        self._scan_hub_real = kw_ml_native.scan_hub

    def tearDown(self):
        kw_ml_native.scan_hub = self._scan_hub_real
        self.tmp.cleanup()

    def test_buscar_hub_enfileira_com_flag_e_log(self):
        def fake_scan_hub(page, *, rodada=0, termo_categoria=None,
                          scrolls=4, filtros=None):
            return ({"ganhos_extras": [
                        linha_hub(badge="Cupom Afiliado | Ganhos extras 12%")],
                     "mais_vendidos": [
                        linha_hub(
                            titulo="Tênis Corrida Adidas Runfalcon",
                            url="https://www.mercadolivre.com.br/tenis/p/MLB222")]},
                    {"recomendados": "filtro_nao_encontrado"})
        kw_ml_native.scan_hub = fake_scan_hub
        logs = []
        contagens = Counter()
        with Fila(self.db) as fila:
            _buscar_hub(None, SettingsFake(), AutoConfig(), fila, 0,
                        logs.append, contagens, [])
            pendentes = fila.pendentes(10)
        self.assertEqual(contagens["hub_ganhos_extras_cartoes"], 1)
        self.assertEqual(contagens["hub_ganhos_extras_com_cupom"], 1)
        self.assertEqual(contagens["hub_recomendados_erro"], 1)
        self.assertTrue(any("Hub Ganhos extras: funil 1 cartoes lidos" in linha
                            and "1 com Cupom Afiliado" in linha
                            for linha in logs))
        com_etiqueta = [o for o in pendentes if o.cupom_afiliado]
        self.assertEqual(len(com_etiqueta), 1)
        self.assertEqual(com_etiqueta[0].fonte_hub, "ganhos_extras")
        self.assertEqual(com_etiqueta[0].ganhos_extras_pct, 12.0)

    def test_flag_persistida_na_fila(self):
        with Fila(self.db) as fila:
            fila.adicionar(Oferta(
                titulo="Fone Bluetooth JBL Tune",
                url="https://www.mercadolivre.com.br/fone/p/MLB9",
                preco=239.0, preco_antigo=399.0, nota=4.8, vendidos=500,
                fonte_hub="mais_vendidos", cupom_afiliado=True,
                ganhos_extras_pct=16.0, loja_oficial=True))
            lida = fila.pendentes(1)[0]
        self.assertTrue(lida.cupom_afiliado)
        self.assertEqual(lida.ganhos_extras_pct, 16.0)
        self.assertTrue(lida.loja_oficial)

    def test_hub_repropaga_stop_pilot(self):
        def blocked(*args, **kwargs):
            raise StopPilot("verificacao_de_seguranca_visivel")
        kw_ml_native.scan_hub = blocked
        with Fila(self.db) as fila:
            with self.assertRaisesRegex(StopPilot, "verificacao_de_seguranca_visivel"):
                _buscar_ml(None, SettingsFake(), AutoConfig(), fila, 0,
                           lambda *_: None, Counter(), [])

    def test_hub_helpers_repropagam_stop_pilot(self):
        page = Mock()
        page.url = kw_ml_native.HUB
        page.get_by_text.return_value.count.return_value = 1
        item = page.get_by_text.return_value.nth.return_value
        item.is_visible.return_value = True
        item.click.side_effect = StopPilot("verificacao_de_seguranca_visivel")
        with self.assertRaises(StopPilot):
            _clicar_texto_exato(page, "Ganhos extras")
        campo = page.locator.return_value
        campo.count.return_value = 1
        campo.fill.side_effect = StopPilot("acesso_http_403")
        with self.assertRaises(StopPilot):
            _buscar_no_hub(page, "fone")


if __name__ == "__main__":
    unittest.main()
