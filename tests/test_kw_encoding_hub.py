"""Encoding emoji Windows + hub 0 cartoes (log real 2026-12-21 18:29).
Dry-run com 🚨🛒🎟️ nao pode derrubar; hub generico/diagnostico."""
import io
import os
from pathlib import Path
import subprocess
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
from kw_auto import Oferta, Registro, forcar_utf8, imprimir_seguro, montar_mensagem

BASE = Path(__file__).resolve().parent.parent


class EncodingTests(unittest.TestCase):
    def test_mensagem_com_emoji_imprime_em_charmap(self):
        oferta = Oferta(titulo="Fone JBL", url="https://x/p/MLB1",
                        preco=100.0, preco_antigo=200.0,
                        link_afiliado="https://meli.la/abc")
        texto = montar_mensagem(oferta)
        self.assertIn("🚨", texto)
        buffer = io.BytesIO()
        fluxo = io.TextIOWrapper(buffer, encoding="cp1252", errors="strict")
        imprimir_seguro(texto, arquivo=fluxo)  # nao levanta
        fluxo.flush()
        self.assertIn("🚨", buffer.getvalue().decode("utf-8"))

    def test_registro_nao_derruba_com_emoji(self):
        Registro(caminho=None)("🚨 oferta 🛒 🎟️ cupom")

    def test_subprocesso_com_env_do_admin(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        r = subprocess.run(
            [sys.executable, "-c",
             "import kw_auto; kw_auto.imprimir_seguro('🚨🛒🎟️ ok')"],
            cwd=BASE, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("🚨🛒🎟️ ok", r.stdout)

    def test_forcar_utf8_idempotente(self):
        forcar_utf8()
        forcar_utf8()


class PageFake:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.mouse = types.SimpleNamespace(wheel=lambda *a: None)

    def evaluate(self, js):
        return self.respostas.pop(0)

    def wait_for_timeout(self, ms):
        pass


class HubGenericoTests(unittest.TestCase):
    def test_fallback_generico_quando_poly_card_zero(self):
        linha = {"url": "https://www.mercadolivre.com.br/fone/p/MLB9",
                 "title": "Fone JBL Tune", "current": {"fraction": "239", "cents": "00"},
                 "previous": {"fraction": "399", "cents": "00"}, "image": "",
                 "rating_text": "", "sold_text": "", "coupon_text": "",
                 "badge_text": "Cupom Afiliado", "card_text": "Fone R$ 239"}
        page = PageFake([[], [linha]])
        rows, diag = kw_ml_native._ler_cartoes_hub(page)
        self.assertEqual(rows, [linha])
        self.assertIsNone(diag)

    def test_zero_cartoes_devolve_diagnostico(self):
        diag = {"titulo": "Hub", "url": "https://www.mercadolivre.com.br/afiliados/hub",
                "links_produto": 0, "links_total": 42, "inputs": ["Busque produtos"],
                "tem_selecionados": True}
        page = PageFake([[], [], diag])
        rows, resultado = kw_ml_native._ler_cartoes_hub(page)
        self.assertEqual(rows, [])
        self.assertEqual(resultado["links_produto"], 0)

    def test_hub_js_exige_link_de_produto(self):
        self.assertIn(r"\/p\/MLB", kw_ml_native.HUB_CARD_JS)
        self.assertIn("links_produto", kw_ml_native.HUB_DIAG_JS)


if __name__ == "__main__":
    unittest.main()
