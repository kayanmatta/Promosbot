"""Modo "so as 5 abas": hub Ganhos extras + Mais vendidos e as 3 abas
de ofertas, sem buscas de catalogo nem Amazon/Shopee. So fakes."""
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
    catalogo.OUT = set()
    catalogo.PRIORITY = {"Outros": "baixa"}
    tools.global_catalog = catalogo
    sys.modules.setdefault("tools", tools)
    sys.modules["tools.global_catalog"] = catalogo

import kw_auto
import kw_ml_native
from kw_auto import AutoConfig, Fila, _config_dos_args, buscar_e_enfileirar
from kw_ml_native import filtros_hub_selecionados


def linha(titulo, url):
    return {"url": url, "title": titulo,
            "current": {"fraction": "100", "cents": "00"},
            "previous": {"fraction": "200", "cents": "00"},
            "image": "", "rating_text": "4,8",
            "sold_text": "+1000 vendidos", "coupon_text": "",
            "badge_text": "", "card_text": titulo}


class SettingsFake:
    search_queries = ["fone bluetooth"]
    amazon_tag = "tag-20"
    shopee_feed_url = ""

    def secrets(self):
        return []


class CincoAbasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fila = Fila(Path(self.tmp.name) / "kw.db")
        self.chamadas = {}
        self.originais = {}
        for nome in ("scan_hub", "scan_abas_ofertas", "scan"):
            self.originais[nome] = getattr(kw_ml_native, nome)
        for nome in ("_buscar_amazon", "_buscar_shopee"):
            self.originais[nome] = getattr(kw_auto, nome)

        def scan_hub(page, *, rodada=0, termo_categoria=None, scrolls=4,
                     filtros=None):
            self.chamadas["hub"] = {"termo": termo_categoria,
                                    "scrolls": scrolls, "filtros": filtros}
            return ({"ganhos_extras": [linha(
                        "Fone Bluetooth JBL Tune",
                        "https://www.mercadolivre.com.br/f/p/MLB1")],
                     "mais_vendidos": [linha(
                        "Tenis Corrida Nike Air",
                        "https://www.mercadolivre.com.br/t/p/MLB2")]}, {})

        def scan_abas(page, *, scrolls_por_aba=None):
            self.chamadas["abas"] = scrolls_por_aba
            return {"relampago": [linha(
                        "Air Fryer Mondial 5L",
                        "https://www.mercadolivre.com.br/a/p/MLB3")],
                    "imbativeis": [linha(
                        "Perfume Natura Kaiak",
                        "https://www.mercadolivre.com.br/p/p/MLB4")],
                    "todas": [linha(
                        "Mouse Gamer Logitech G203",
                        "https://www.mercadolivre.com.br/m/p/MLB5")]}

        def scan_catalogo(*a, **k):
            self.chamadas["catalogo"] = True
            return [], 0

        kw_ml_native.scan_hub = scan_hub
        kw_ml_native.scan_abas_ofertas = scan_abas
        kw_ml_native.scan = scan_catalogo
        kw_auto._buscar_amazon = lambda *a, **k: self.chamadas.update(
            amazon=True)
        kw_auto._buscar_shopee = lambda *a, **k: self.chamadas.update(
            shopee=True)
        self.logs = []

    def tearDown(self):
        for nome, fn in self.originais.items():
            alvo = kw_ml_native if nome.startswith("scan") else kw_auto
            setattr(alvo, nome, fn)
        self.fila.fechar() if hasattr(self.fila, "fechar") else None
        self.tmp.cleanup()

    def test_padrao_e_cinco_abas_e_cli(self):
        self.assertEqual(AutoConfig().fontes_busca, "cinco_abas")
        args = types.SimpleNamespace(fontes_busca="completa")
        self.assertEqual(_config_dos_args(args).fontes_busca, "completa")
        args = types.SimpleNamespace(busca_completa=True)
        self.assertEqual(_config_dos_args(args).fontes_busca, "completa")

    def test_filtros_hub_ordem_fixa(self):
        self.assertEqual(
            filtros_hub_selecionados(["ganhos_extras", "mais_vendidos"]),
            [("ganhos_extras", "Ganhos extras"),
             ("mais_vendidos", "Mais vendidos")])

    def test_busca_so_cinco_fontes(self):
        cfg = AutoConfig(fontes_busca="cinco_abas")
        buscar_e_enfileirar(object(), SettingsFake(), cfg, self.fila, 0,
                            self.logs.append)
        self.assertEqual(self.chamadas["hub"]["filtros"],
                         ["ganhos_extras", "mais_vendidos"])
        self.assertIsNone(self.chamadas["hub"]["termo"])
        self.assertGreaterEqual(self.chamadas["hub"]["scrolls"], 6)
        self.assertEqual(self.chamadas["abas"],
                         {"relampago": 8, "imbativeis": 8, "todas": 10})
        self.assertNotIn("catalogo", self.chamadas)
        self.assertNotIn("amazon", self.chamadas)
        self.assertNotIn("shopee", self.chamadas)
        texto = "\n".join(self.logs)
        for fonte in ("Hub Ganhos extras:", "Hub Mais vendidos:",
                      "Aba Ofertas relâmpago:", "Aba Preços Imbatíveis:",
                      "Aba Todas as ofertas:"):
            self.assertIn(fonte, texto)


if __name__ == "__main__":
    unittest.main()
