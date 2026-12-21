"""Rendimento das 5 abas: filtro de busca nao corta cartao de aba/hub.

Cartao de aba sem nota/vendidos/marca entra (bonus de score quando
presente), preco Pix/de-por andes recuperado sem inventar, conflito
de URL nao some, teto folgado e funil por fonte no log. So fakes."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import sys
import tempfile
import types
import unittest

for nome, attrs in {
    "formatter": {"money": lambda v: str(v)},
    "kw_ml_bridge": {"account_check": lambda *a: None,
                     "affiliate_check": lambda *a: None,
                     "original_identity": lambda v: (v, "catalog"),
                     "HOSTS": {"www.mercadolivre.com.br",
                               "mercadolivre.com.br"}},
    "kw_pega": {"strip_tracking": lambda v: v},
    "shopee_curation": {"policy": lambda *a: False},
    "utils": {"redact": lambda texto, *_: texto},
}.items():
    if nome not in sys.modules:
        modulo = types.ModuleType(nome)
        for chave, valor in attrs.items():
            setattr(modulo, chave, valor)
        sys.modules[nome] = modulo
if "tools.global_catalog" not in sys.modules:
    tools = types.ModuleType("tools")
    catalogo = types.ModuleType("tools.global_catalog")
    catalogo.classify = lambda *_: ("Outros", None)
    catalogo.OUT = "Outros"
    catalogo.PRIORITY = {"Outros": "baixa"}
    tools.global_catalog = catalogo
    sys.modules.setdefault("tools", tools)
    sys.modules["tools.global_catalog"] = catalogo

import kw_auto
from kw_auto import AutoConfig, Fila, Oferta, _enfileirar_lote
from kw_ml_native import cards_from_rows, precos_cartao


class SettingsFake:
    def secrets(self):
        return []


def linha(titulo="Produto Generico Sem Marca Xpto", url=None, **kw):
    base = {"url": url or "https://www.mercadolivre.com.br/p/p/MLB900",
            "title": titulo,
            "current": {"fraction": "100", "cents": "00"},
            "previous": {"fraction": "200", "cents": "00"},
            "image": "", "rating_text": "", "sold_text": "",
            "coupon_text": "", "badge_text": "",
            "card_text": f"{titulo} R$ 200 R$ 100 50% OFF"}
    base.update(kw)
    return base


class FiltroAbaTests(unittest.TestCase):
    def test_aba_sem_nota_vendidos_monitora_sem_descartar(self):
        # Curadoria nova: marca confiavel sem nota/vendidos nao e
        # descartada, mas tambem nao publica sem prova: monitora.
        from kw_auto import avaliar_curadoria
        oferta = Oferta(titulo="Air Fryer Britânia 5L",
                        url="https://www.mercadolivre.com.br/p/p/MLB1",
                        preco=100, preco_antigo=200, fonte_aba="todas")
        self.assertIsNone(oferta.motivo_recusa(AutoConfig()))
        self.assertEqual(avaliar_curadoria(oferta)["estado"], "monitorar")

    def test_generico_bloqueado_mesmo_na_aba(self):
        oferta = Oferta(titulo="Produto Generico Sem Marca Xpto",
                        url="https://www.mercadolivre.com.br/p/p/MLB1",
                        preco=100, preco_antigo=200, fonte_aba="todas")
        self.assertIsNotNone(oferta.motivo_recusa(AutoConfig()))

    def test_nota_comprovada_baixa_recusa_mesmo_na_aba(self):
        oferta = Oferta(titulo="Produto Xpto", preco=100, preco_antigo=200,
                        url="https://www.mercadolivre.com.br/p/p/MLB1",
                        nota=3.9, fonte_aba="relampago")
        self.assertEqual(oferta.motivo_recusa(AutoConfig()),
                         "nota_abaixo_da_minima")

    def test_categoria_fora_curadoria_aceita_na_aba(self):
        cartoes, counts = cards_from_rows(
            [linha()], SettingsFake(), limit=10, fonte_curada=True)
        self.assertEqual(len(cartoes), 1)
        self.assertEqual(counts["fora_curadoria_aceita_aba"], 1)
        cartoes2, counts2 = cards_from_rows(
            [linha()], SettingsFake(), limit=10)
        self.assertEqual(len(cartoes2), 0)
        self.assertEqual(counts2["fora_curadoria"], 1)


class PrecoCartaoTests(unittest.TestCase):
    def test_pix_no_texto_com_anterior(self):
        atual, antigo, recuperado = precos_cartao(linha(
            current=None, previous=None,
            card_text="Produto R$ 200,00 R$ 90,00 no Pix 55% OFF "
                      "ou 10x de R$ 10,00 sem juros"))
        self.assertEqual(atual, Decimal("90.00"))
        self.assertEqual(antigo, Decimal("200.00"))
        self.assertTrue(recuperado)

    def test_andes_price_values_parcela_fora(self):
        atual, antigo, _ = precos_cartao(linha(
            current=None, previous=None, card_text="Produto",
            price_values=[
                {"fraction": "1.299", "cents": "90", "previous": True},
                {"fraction": "899", "cents": "90"},
                {"fraction": "89", "cents": "99", "installment": True},
            ]))
        self.assertEqual(atual, Decimal("899.90"))
        self.assertEqual(antigo, Decimal("1299.90"))

    def test_sem_par_coerente_nao_inventa_anterior(self):
        atual, antigo, _ = precos_cartao(linha(
            current=None, previous=None,
            card_text="Produto R$ 100,00 + frete de R$ 19,90"))
        self.assertEqual(atual, Decimal("100.00"))
        self.assertIsNone(antigo)

    def test_conflito_url_mantem_melhor_leitura(self):
        rows = [linha(current=None, previous=None,
                      card_text="Produto Generico"),
                linha()]
        cartoes, counts = cards_from_rows(
            rows, SettingsFake(), limit=10, fonte_curada=True)
        self.assertEqual(len(cartoes), 1)
        self.assertEqual(cartoes[0].price, Decimal("100.00"))
        self.assertEqual(counts["conflitos"], 1)
        self.assertEqual(counts["com_preco_comprovado"], 1)


class TetoEFunilTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fila = Fila(Path(self.tmp.name) / "kw.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_teto_aba_mais_folgado_que_busca(self):
        cfg = AutoConfig()
        marcas = ["Britânia", "Mondial", "Philco", "Tramontina",
                  "Oster", "Arno", "Cadence", "Electrolux", "Consul"]
        ofertas = [Oferta(
            titulo=f"Air Fryer {marcas[i]} Modelo {i} 5L",
            url=f"https://www.mercadolivre.com.br/p{i}/p/MLB{i}",
            preco=100, preco_antigo=200, categoria="Cozinha",
            nota=4.9, vendidos=10000,
            fonte_aba="todas") for i in range(9)]
        contagens = Counter()
        _enfileirar_lote(ofertas, cfg, self.fila, contagens, [])
        # Teto busca = 6/categoria; aba = 10: as 9 entram.
        self.assertEqual(contagens["novas_na_fila"], 9)
        self.assertEqual(contagens["recusada_teto_categoria"], 0)

    def test_funil_log_por_fonte(self):
        logs = []
        antes = Counter({"novas_na_fila": 0})
        contagens = Counter({"novas_na_fila": 3,
                             "recusada_desconto_abaixo_do_minimo": 40,
                             "recusada_teto_categoria": 5})
        kw_auto._log_funil_fonte(
            logs.append, "Aba Todas as ofertas", [1] * 100,
            {"com_preco_comprovado": 80}, [1] * 50, antes, contagens, 3)
        texto = logs[0]
        self.assertIn("funil 100 cartoes lidos -> 80 com preco "
                      "comprovado -> 50 candidatos -> 3 novas na fila",
                      texto)
        self.assertIn("desconto_abaixo_do_minimo=40", texto)
        self.assertIn("teto_categoria=5", texto)


if __name__ == "__main__":
    unittest.main()
