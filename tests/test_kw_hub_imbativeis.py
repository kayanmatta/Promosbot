"""Hub preco baixo + Imbativeis ausente (log real 2026-12-21 19:48).

Funil hub 28 -> 4: policy de curadoria antiga cortava cartao de
aba/hub (fora_curadoria=109/163). Aba curada so barra proibido.
Preco por aria-label e amostra de diagnostico; Imbativeis por
clique no texto, sem URL chutada. So fakes."""
from decimal import Decimal
import sys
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
    # Policy antiga: truthy para quase tudo (curadoria Shopee).
    "shopee_curation": {"policy": lambda *a: "fora_da_curadoria"},
    "utils": {"redact": lambda texto, *_: texto},
}.items():
    modulo = types.ModuleType(nome)
    for chave, valor in attrs.items():
        setattr(modulo, chave, valor)
    sys.modules[nome] = modulo
tools = types.ModuleType("tools")
catalogo = types.ModuleType("tools.global_catalog")
catalogo.classify = lambda *_: ("Outros", None)
catalogo.OUT = "Outros"
catalogo.PRIORITY = {"Outros": "baixa"}
tools.global_catalog = catalogo
sys.modules["tools"] = tools
sys.modules["tools.global_catalog"] = catalogo
for nome in ("kw_ml_native", "kw_auto"):
    sys.modules.pop(nome, None)

import kw_ml_native
from kw_ml_native import (amostra_sem_preco, cards_from_rows,
                          extrair_abas_ofertas, precos_cartao,
                          scan_abas_ofertas)


class SettingsFake:
    def secrets(self):
        return []


def linha(titulo="Panela de Pressao Eletrica Mondial 5L", **kw):
    base = {"url": "https://www.mercadolivre.com.br/panela/p/MLB123",
            "title": titulo,
            "current": {"fraction": "299", "cents": "90"},
            "previous": {"fraction": "499", "cents": "90"},
            "image": "", "rating_text": "", "sold_text": "",
            "coupon_text": "", "badge_text": "",
            "card_text": f"{titulo} R$ 499,90 R$ 299,90 40% OFF"}
    base.update(kw)
    return base


class PolicyAbaTests(unittest.TestCase):
    def test_curadoria_antiga_nao_corta_aba_hub(self):
        cartoes, counts = cards_from_rows(
            [linha()], SettingsFake(), limit=10, fonte_curada=True)
        self.assertEqual(len(cartoes), 1)
        self.assertEqual(counts["fora_curadoria"], 0)
        self.assertEqual(counts["policy_curadoria_ignorada_aba"], 1)
        self.assertEqual(counts["com_preco_comprovado"], 1)

    def test_busca_continua_respeitando_policy(self):
        cartoes, counts = cards_from_rows(
            [linha()], SettingsFake(), limit=10)
        self.assertEqual(len(cartoes), 0)
        self.assertEqual(counts["fora_curadoria"], 1)

    def test_proibido_de_verdade_barra_aba(self):
        cartoes, counts = cards_from_rows(
            [linha(titulo="Pistola de Pintura Profissional 800W")],
            SettingsFake(), limit=10, fonte_curada=True)
        # Pistola de pintura nao e arma: entra.
        self.assertEqual(len(cartoes), 1)
        cartoes, counts = cards_from_rows(
            [linha(titulo="Municao Calibre 38 Caixa 50 Unidades")],
            SettingsFake(), limit=10, fonte_curada=True)
        self.assertEqual(len(cartoes), 0)
        self.assertEqual(counts["proibido_barrado_aba"], 1)


class PrecoHubTests(unittest.TestCase):
    def test_preco_so_no_aria_label(self):
        atual, antigo, _ = precos_cartao(linha(
            current=None, previous=None, card_text="Panela Mondial",
            price_aria=["Preco anterior 499 reais e 90 centavos",
                        "Preco atual R$ 299,90"]))
        self.assertEqual(atual, Decimal("299.90"))
        self.assertEqual(antigo, Decimal("499.90"))

    def test_amostra_sem_preco_para_log(self):
        amostras = amostra_sem_preco([
            linha(current=None, previous=None,
                  card_text="Panela Mondial em ate 10x sem juros"),
            linha()])
        self.assertEqual(len(amostras), 1)
        self.assertIn("Panela de Pressao", amostras[0])

    def test_js_contexto_nao_marca_parcela_vizinha(self):
        # Regressao: contexto subia nos pais e o preco principal
        # virava parcela por causa do texto vizinho.
        for js in (kw_ml_native.HUB_CARD_JS, kw_ml_native.CARD_JS):
            self.assertIn("contextoPreco", js)
            self.assertNotIn("ctx += ' ' + (n.innerText", js)
            self.assertIn("aria-label", js)


class ImbativeisTests(unittest.TestCase):
    def test_extrai_aba_com_texto_extra(self):
        abas = extrair_abas_ofertas([
            {"texto": "Preços Imbatíveis do dia",
             "href": "https://www.mercadolivre.com.br/ofertas?container_id=X"},
            {"texto": "Preços Imbatíveis", "href": ""}])
        self.assertIn("container_id=X", abas["imbativeis"])

    def test_sem_link_clica_no_texto(self):
        cliques = []

        class ItemFake:
            def __init__(self, texto):
                self._texto = texto

            def is_visible(self):
                return True

            def inner_text(self, timeout=None):
                return self._texto

            def click(self, timeout=None):
                cliques.append(self._texto)

        class AlvoFake:
            def __init__(self, itens):
                self._itens = itens

            def count(self):
                return len(self._itens)

            def nth(self, i):
                return self._itens[i]

        class PageFake:
            url = "https://www.mercadolivre.com.br/ofertas"

            def __init__(self):
                self.mouse = types.SimpleNamespace(wheel=lambda *a: None)
                self._avaliacoes = 0

            def goto(self, url, **kw):
                self.url = url
                return types.SimpleNamespace(status=200)

            def wait_for_timeout(self, ms):
                pass

            def evaluate(self, js):
                self._avaliacoes += 1
                if js is kw_ml_native.ABAS_JS:
                    return [{"texto": "Preços Imbatíveis", "href": ""}]
                if js is kw_ml_native.CHALLENGE_JS:
                    return {"captcha_visivel": False,
                            "senha_visivel": False,
                            "frase_verificacao": False}
                return [linha()]

            def get_by_text(self, rotulo, exact=False):
                if rotulo == "Preços Imbatíveis":
                    return AlvoFake([ItemFake(rotulo)])
                return AlvoFake([])

        resultado = scan_abas_ofertas(
            PageFake(), scrolls_por_aba={"imbativeis": 1})
        self.assertIn("imbativeis", resultado)
        self.assertEqual(len(resultado["imbativeis"]), 1)
        self.assertEqual(cliques, ["Preços Imbatíveis"])


if __name__ == "__main__":
    unittest.main()
