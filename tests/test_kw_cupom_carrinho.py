"""Teste de cupom no carrinho + esgotado, so com fakes (sem conta real)."""
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import types
import unittest

# Stubs dos modulos do promos que kw_ml_native importa (fora do PC).
for nome, attrs in {
    "formatter": {"money": lambda v: str(v)},
    "kw_ml_bridge": {"account_check": lambda *a: None,
                     "affiliate_check": lambda *a: None,
                     "original_identity": lambda v: (v, "catalog"),
                     "HOSTS": {"www.mercadolivre.com.br",
                               "mercadolivre.com.br"}},
    "kw_pega": {"strip_tracking": lambda v: v},
    "shopee_curation": {"policy": object()},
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
    catalogo.PRIORITY = {}
    tools.global_catalog = catalogo
    sys.modules.setdefault("tools", tools)
    sys.modules["tools.global_catalog"] = catalogo

import kw_cupons
import kw_ml_native
from kw_auto import AutoConfig, Fila, Oferta, aplicar_cupom, montar_mensagem
from kw_cupons import Cupom, Cupons, parse_esgotados
from kw_ml_native import interpretar_carrinho, testar_cupom_carrinho


def oferta(**kw):
    base = dict(titulo="Fone Bluetooth JBL Tune",
                url="https://www.mercadolivre.com.br/fone/p/MLB1",
                preco=239.0, preco_antigo=399.0, nota=4.8, vendidos=500,
                link_afiliado="https://meli.la/abc123")
    base.update(kw)
    return Oferta(**base)


class FakePage:
    """Pagina falsa: responde pelos marcadores KW:* dos JS do motor."""

    def __init__(self, texto_carrinho="", falhar_em=None, grupos=None,
                 preco=None, itens_previos=None, nao_registra=(),
                 falhar_adicionar_vezes=0, adicionar_sem_entrar_vezes=0):
        self.url = "https://www.mercadolivre.com.br/fone/p/MLB1"
        self.texto_carrinho = texto_carrinho
        self.falhar_em = falhar_em  # marcador que retorna ok=False
        # Botao que so aparece depois de esperar/rolar, e clique que
        # registra mas nao coloca o item no carrinho (22/12 ao vivo).
        self.falhar_adicionar_vezes = falhar_adicionar_vezes
        self.adicionar_sem_entrar_vezes = adicionar_sem_entrar_vezes
        self.passos = []
        self.grupos = grupos or []  # variacoes da pagina do produto
        self.preco = preco
        self.clicadas = []
        self.itens = [dict(i) for i in (itens_previos or [])]
        self.nao_registra = set(nao_registra)  # textos cujo clique nao pega

    def goto(self, url, wait_until=None, timeout=None):
        self.url = url
        self.passos.append(f"goto:{url}")
        return types.SimpleNamespace(status=200)

    def wait_for_timeout(self, _ms):
        pass

    def evaluate(self, script, arg=None):
        if "KW:variacao_opcoes" in script:
            self.passos.append("variacao_opcoes")
            return {"grupos": [dict(g, opcoes=[dict(o) for o in g["opcoes"]])
                               for g in self.grupos]}
        if "KW:variacao_abrir" in script:
            self.passos.append("variacao_abrir")
            for g in self.grupos:
                if g.pop("abrir", False):
                    g["opcoes"] = [{"texto": t, "disponivel": True,
                                    "selecionada": False}
                                   for t in ("38", "40", "41", "42")]
            return {"ok": True}
        if "KW:variacao_clicar" in script:
            self.passos.append(f"variacao_clicar:{arg['texto']}")
            self.clicadas.append(arg["texto"])
            if arg["texto"] not in self.nao_registra:
                for g in self.grupos:
                    if g["rotulo"] == arg["rotulo"]:
                        g["selecionada"] = arg["texto"]
            return {"ok": True}
        if "andes-money-amount" in script and "KW:" not in script:
            return {"current": self.preco, "previous": None}
        if "CHALLENGE" in script or "captcha" in script and "KW:" not in script:
            return {"captcha_visivel": False, "senha_visivel": False,
                    "frase_verificacao": False}
        if "KW:itens" in script:
            self.passos.append("itens")
            return {"itens": [dict(i) for i in self.itens],
                    "vazio": not self.itens}
        if "KW:rolar" in script:
            self.passos.append("rolar")
            return {"ok": True}
        for marcador in ("adicionar", "aplicar", "ler", "remover"):
            if f"KW:{marcador}" in script:
                self.passos.append(marcador)
                if self.falhar_em == marcador:
                    return {"ok": False, "motivo": f"sem_{marcador}"}
                if marcador == "adicionar":
                    if self.falhar_adicionar_vezes > 0:
                        self.falhar_adicionar_vezes -= 1
                        return {"ok": False,
                                "motivo": "botao_adicionar_nao_encontrado"}
                    if self.adicionar_sem_entrar_vezes > 0:
                        self.adicionar_sem_entrar_vezes -= 1
                        return {"ok": True}
                    self.itens.append({"titulo": "Fone Bluetooth JBL Tune",
                                       "qtd": 1, "preco": 239.0})
                if marcador == "remover":
                    alvo = arg or (self.itens[0]["titulo"] if self.itens else "")
                    antes = len(self.itens)
                    self.itens = [i for i in self.itens
                                  if alvo[:40].lower() not in i["titulo"].lower()
                                  and i["titulo"][:40].lower() not in alvo.lower()]
                    if len(self.itens) == antes:
                        return {"ok": False, "motivo": "sem_remover"}
                if marcador == "ler":
                    return {"texto": self.texto_carrinho, "url": self.url}
                return {"ok": True}
        return {"captcha_visivel": False, "senha_visivel": False,
                "frase_verificacao": False}


class InterpretarCarrinhoTests(unittest.TestCase):
    def test_pegou_com_valor(self):
        r = interpretar_carrinho(
            "Resumo\nCupom MELITD\n-R$ 20,00\nTotal R$ 219,00", "MELITD")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(r["desconto"], 20.0)

    def test_recusado_esgotado(self):
        r = interpretar_carrinho("Este cupom esta esgotado.", "MELITD")
        self.assertEqual(r["estado"], "nao_pegou")

    def test_sem_evidencia_nao_testavel(self):
        r = interpretar_carrinho("Carrinho\nTotal R$ 239,00", "MELITD")
        self.assertEqual(r["estado"], "nao_testavel")

    def test_outro_desconto_nao_prova(self):
        r = interpretar_carrinho("Desconto Pix\n-R$ 10,00", "MELITD")
        self.assertEqual(r["estado"], "nao_testavel")


class FluxoCarrinhoFakeTests(unittest.TestCase):
    def test_fluxo_completo_remove_item_e_nao_compra(self):
        page = FakePage("Cupom BOM25\n-R$ 59,75\nTotal R$ 179,25")
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(r["desconto"], 59.75)
        self.assertEqual(page.passos.count("adicionar"), 1)
        self.assertEqual(page.passos.count("aplicar"), 1)
        self.assertIn("remover", page.passos)

    def test_sem_botao_adicionar_nao_testavel(self):
        page = FakePage(falhar_em="adicionar")
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "nao_testavel")
        self.assertNotIn("aplicar", page.passos)
        self.assertNotIn("remover", page.passos)  # nao adicionou, nao remove
        # Insiste algumas vezes (esperar/rolar) antes de desistir.
        self.assertGreaterEqual(page.passos.count("adicionar"), 3)
        self.assertIn("rolar", page.passos)

    def test_botao_que_aparece_depois_de_rolar(self):
        page = FakePage("Cupom BOM25\n-R$ 20,00",
                        falhar_adicionar_vezes=2)
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.passos.count("adicionar"), 3)
        self.assertEqual(page.itens, [])  # limpou no fim

    def test_clique_que_nao_coloca_no_carrinho_tenta_de_novo(self):
        page = FakePage("Cupom BOM25\n-R$ 20,00",
                        adicionar_sem_entrar_vezes=1)
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.passos.count("adicionar"), 2)
        self.assertEqual(page.itens, [])  # uma unidade so, removida


def grupo_voltagem(*textos, selecionada=None, indisponiveis=()):
    return {"rotulo": "voltagem", "selecionada": selecionada,
            "opcoes": [{"texto": t, "disponivel": t not in indisponiveis,
                        "selecionada": t == selecionada} for t in textos]}


class VariacaoCarrinhoTests(unittest.TestCase):
    def test_voltagem_obrigatoria_escolhe_127_e_testa(self):
        page = FakePage("Cupom BOM25\n-R$ 20,00",
                        grupos=[grupo_voltagem("220V", "127V")])
        logs = []
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  log=logs.append)
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.clicadas, ["127V"])
        self.assertLess(page.passos.index("variacao_clicar:127V"),
                        page.passos.index("adicionar"))
        self.assertTrue(any("127V" in linha for linha in logs))

    def test_bivolt_preferido(self):
        page = FakePage("Cupom BOM25\n-R$ 20,00",
                        grupos=[grupo_voltagem("127V", "Bivolt", "220V")])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.clicadas, ["Bivolt"])

    def test_sem_opcao_disponivel_nao_testavel(self):
        page = FakePage(grupos=[grupo_voltagem(
            "127V", "220V", indisponiveis=("127V", "220V"))])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "nao_testavel")
        self.assertEqual(r["motivo"], "variacao_nao_escolhida")
        self.assertNotIn("adicionar", page.passos)
        self.assertNotIn("aplicar", page.passos)

    def test_ja_selecionada_nao_mexe_e_sem_variacao_fluxo_normal(self):
        page = FakePage("Cupom BOM25\n-R$ 20,00",
                        grupos=[grupo_voltagem("127V", "220V",
                                               selecionada="220V")])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.clicadas, [])
        page2 = FakePage("Cupom BOM25\n-R$ 20,00")
        r2 = testar_cupom_carrinho(page2, oferta().url, "BOM25")
        self.assertEqual(r2["estado"], "pegou")
        self.assertEqual(page2.clicadas, [])

    def test_tamanho_primeira_disponivel(self):
        grupo = {"rotulo": "tamanho", "selecionada": None, "opcoes": [
            {"texto": "P", "disponivel": False, "selecionada": False},
            {"texto": "M", "disponivel": True, "selecionada": False},
            {"texto": "G", "disponivel": True, "selecionada": False}]}
        page = FakePage("Cupom BOM25\n-R$ 20,00", grupos=[grupo])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.clicadas, ["M"])


def grupo_tamanho(*textos, indisponiveis=()):
    return {"rotulo": "tamanho", "selecionada": None,
            "opcoes": [{"texto": t, "disponivel": t not in indisponiveis,
                        "selecionada": False} for t in textos]}


class TamanhoTenisTests(unittest.TestCase):
    def test_grade_completa_escolhe_41(self):
        grade = [str(n) for n in range(34, 45)]
        page = FakePage("Cupom BOM25\n-R$ 20,00",
                        grupos=[grupo_tamanho(*grade)])
        logs = []
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  log=logs.append)
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.clicadas, ["41"])
        self.assertTrue(any("tamanho = 41" in l for l in logs))

    def test_esgotados_pulados(self):
        grade = [str(n) for n in range(34, 45)]
        page = FakePage("Cupom BOM25\n-R$ 20,00", grupos=[
            grupo_tamanho(*grade, indisponiveis=("40", "41", "42"))])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.clicadas, ["39"])  # mais perto do meio

    def test_so_38_e_44_escolhe_meio(self):
        page = FakePage("Cupom BOM25\n-R$ 20,00",
                        grupos=[grupo_tamanho("38", "44")])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.clicadas, ["38"])

    def test_meio_numero(self):
        page = FakePage("Cupom BOM25\n-R$ 20,00", grupos=[
            grupo_tamanho("39", "40,5", "43")])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(page.clicadas, ["40,5"])

    def test_clique_que_nao_registra_tenta_outro_tamanho(self):
        grade = [str(n) for n in range(38, 45)]
        page = FakePage("Cupom BOM25\n-R$ 20,00",
                        grupos=[grupo_tamanho(*grade)],
                        nao_registra=("41",))
        logs = []
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  log=logs.append)
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.clicadas, ["41", "40"])
        self.assertTrue(any("nao registrou" in l for l in logs))

    def test_grade_fechada_abre_e_escolhe(self):
        grupo = {"rotulo": "tamanho", "selecionada": None, "opcoes": [],
                 "abrir": True}
        page = FakePage("Cupom BOM25\n-R$ 20,00", grupos=[grupo])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25")
        self.assertEqual(r["estado"], "pegou")
        self.assertIn("variacao_abrir", page.passos)
        self.assertEqual(page.clicadas, ["41"])

    def test_sem_clique_diagnostica(self):
        page = FakePage(grupos=[grupo_tamanho(
            "40", "41", indisponiveis=("40", "41"))])
        logs = []
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  log=logs.append)
        self.assertEqual(r["estado"], "nao_testavel")
        self.assertEqual(r["motivo"], "variacao_nao_escolhida")
        self.assertNotIn("adicionar", page.passos)
        diag = [l for l in logs if "opcoes lidas" in l]
        self.assertTrue(diag)
        self.assertIn("desabilitadas ['40', '41']", diag[0])


class CarrinhoLimpoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.registro = Path(self.tmp.name) / "kw_carrinho_teste.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_vazio_testa_e_limpa_confirmado(self):
        page = FakePage("Cupom BOM25\n-R$ 59,75")
        logs = []
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  log=logs.append,
                                  registro_path=self.registro)
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(r["limpeza"], "ok")
        self.assertEqual(page.itens, [])
        self.assertEqual(kw_ml_native._ler_registro_carrinho(self.registro), [])

    def test_item_previo_desconhecido_bloqueia_sem_apagar(self):
        page = FakePage("Cupom BOM25\n-R$ 59,75", itens_previos=[
            {"titulo": "Compra do Kayan", "qtd": 1, "preco": 100.0}])
        logs = []
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  log=logs.append,
                                  registro_path=self.registro)
        self.assertEqual(r["estado"], "nao_testavel")
        self.assertEqual(r["motivo"], "carrinho_com_itens_previos")
        self.assertNotIn("adicionar", page.passos)
        self.assertNotIn("aplicar", page.passos)
        self.assertEqual(len(page.itens), 1)  # nada apagado
        self.assertTrue(any("esvazie o carrinho" in l for l in logs))

    def test_item_de_teste_anterior_e_limpo_e_testa(self):
        kw_ml_native._salvar_registro_carrinho(
            [{"titulo": "Produto Velho Do Teste", "url": "x",
              "codigo": "VELHO"}], self.registro)
        page = FakePage("Cupom BOM25\n-R$ 59,75", itens_previos=[
            {"titulo": "Produto Velho Do Teste", "qtd": 1, "preco": 50.0}])
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  registro_path=self.registro)
        self.assertEqual(r["estado"], "pegou")
        self.assertEqual(page.itens, [])

    def test_remocao_falha_registra_para_proxima(self):
        page = FakePage("Cupom BOM25\n-R$ 59,75", falhar_em="remover")
        logs = []
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  log=logs.append,
                                  registro_path=self.registro)
        self.assertEqual(r["limpeza"], "falhou")
        registrados = kw_ml_native._ler_registro_carrinho(self.registro)
        self.assertEqual(len(registrados), 1)
        self.assertTrue(any("ERRO" in l for l in logs))

    def test_desconto_incoerente_nao_prova(self):
        page = FakePage("Cupom BOM25\n-R$ 999,00")
        r = testar_cupom_carrinho(page, oferta().url, "BOM25",
                                  registro_path=self.registro)
        self.assertEqual(r["estado"], "nao_testavel")
        self.assertEqual(r["motivo"], "desconto_incoerente")
        self.assertEqual(page.itens, [])

    def test_cache_versao_antiga_ignorado(self):
        db = Path(self.tmp.name) / "kw_auto.db"
        with Cupons(db) as loja:
            loja.registrar_teste_cache(
                "BOM25", oferta().url,
                {"estado": "pegou", "desconto": 10.0, "motivo": "ok",
                 "versao_teste": 1})
            self.assertIsNone(loja.teste_cache("BOM25", oferta().url))
            loja.registrar_teste_cache(
                "BOM25", oferta().url,
                {"estado": "pegou", "desconto": 10.0, "motivo": "ok",
                 "versao_teste": 2})
            self.assertEqual(
                loja.teste_cache("BOM25", oferta().url)["estado"], "pegou")



class EsgotadoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_variantes(self):
        self.assertEqual(parse_esgotados("❌ Cupom MELITD esgotado 😭"),
                         ["MELITD"])
        self.assertEqual(parse_esgotados("esgotou o cupom CUPOMNAHORA30"),
                         ["CUPOMNAHORA30"])
        self.assertEqual(parse_esgotados("cupom esgotado: ICMELI"), ["ICMELI"])
        self.assertEqual(parse_esgotados("Use o cupom abaixo, corre"), [])

    def test_aviso_mata_na_tabela_e_nao_anuncia(self):
        with Fila(self.db) as fila, Cupons(self.db) as loja:
            loja.registrar(Cupom(codigo="MELITD", escopo_tipo="geral", percentual=15,
                                 validade=time.time() + 86400))
            loja.registrar_texto("❌ Cupom MELITD esgotado 😭\n"
                                 "Ative as notificacoes do grupo",
                                 fonte="grupo")
            self.assertEqual(loja.ativos(), [])
            self.assertEqual(loja.por_codigo("MELITD").esgotado, 1)
            o = oferta()
            aplicar_cupom(o, fila, lambda *_: None, page=object(),
                          cfg=AutoConfig(),
                          testador=lambda *_: self.fail("nao devia testar"))
            self.assertIsNone(o.cupom)
            self.assertNotIn("MELITD", montar_mensagem(o))

    def test_migracao_banco_antigo(self):
        con = sqlite3.connect(self.db)
        con.execute("""CREATE TABLE cupons (
            id INTEGER PRIMARY KEY AUTOINCREMENT, codigo TEXT NOT NULL UNIQUE,
            percentual REAL, valor REAL, compra_minima REAL,
            desconto_maximo REAL, validade REAL,
            fonte TEXT NOT NULL DEFAULT '', link TEXT NOT NULL DEFAULT '',
            capturado_em REAL NOT NULL, ativo INTEGER NOT NULL DEFAULT 1)""")
        con.execute("INSERT INTO cupons (codigo, percentual, capturado_em)"
                    " VALUES ('ANTIGO10', 10, ?)", (time.time(),))
        con.commit(); con.close()
        with Cupons(self.db) as loja:
            cupom = loja.por_codigo("ANTIGO10")
            self.assertEqual(cupom.percentual, 10)
            self.assertEqual(cupom.esgotado, 0)
            self.assertIsNone(cupom.testado_em)


class IntegracaoPostTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"
        self.chamadas = []

    def tearDown(self):
        self.tmp.cleanup()

    def _loja_com(self, *cupons):
        loja = Cupons(self.db)
        for cupom in cupons:
            loja.registrar(cupom)
        loja.fechar()

    def test_pegou_preco_final_provado_e_cache(self):
        self._loja_com(Cupom(codigo="BOM25", escopo_tipo="geral", percentual=25,
                             validade=time.time() + 86400))

        def testador(page, url, codigo):
            self.chamadas.append(codigo)
            return {"estado": "pegou", "desconto": 50.0,
                    "preco_final": None, "motivo": "desconto_lido_no_carrinho"}

        with Fila(self.db) as fila:
            o = oferta()
            aplicar_cupom(o, fila, lambda *_: None, page=object(),
                          cfg=AutoConfig(), testador=testador)
            self.assertEqual(o.cupom, "BOM25")
            self.assertEqual(o.cupom_preco_final, 189.0)  # desconto LIDO
            # Segunda vez: cache, sem testar de novo na conta.
            o2 = oferta()
            aplicar_cupom(o2, fila, lambda *_: None, page=object(),
                          cfg=AutoConfig(), testador=testador)
            self.assertEqual(o2.cupom_preco_final, 189.0)
        self.assertEqual(self.chamadas, ["BOM25"])
        with Cupons(self.db) as loja:
            cupom = loja.por_codigo("BOM25")
            self.assertEqual(cupom.teste_resultado, "pegou")
            self.assertIsNotNone(cupom.testado_em)

    def test_nao_pegou_marca_morto_e_tenta_proximo_uma_vez(self):
        self._loja_com(
            Cupom(codigo="MORTO30", escopo_tipo="geral", percentual=30,
                  validade=time.time() + 86400),
            Cupom(codigo="VIVO10", escopo_tipo="geral", percentual=10,
                  validade=time.time() + 86400))

        def testador(page, url, codigo):
            self.chamadas.append(codigo)
            if codigo == "MORTO30":
                return {"estado": "nao_pegou", "desconto": None,
                        "preco_final": None, "motivo": "cupom_recusado"}
            return {"estado": "pegou", "desconto": 23.9,
                    "preco_final": None, "motivo": "ok"}

        with Fila(self.db) as fila:
            o = oferta()
            aplicar_cupom(o, fila, lambda *_: None, page=object(),
                          cfg=AutoConfig(), testador=testador)
        self.assertEqual(self.chamadas, ["MORTO30", "VIVO10"])
        self.assertEqual(o.cupom, "VIVO10")
        with Cupons(self.db) as loja:
            self.assertEqual(loja.por_codigo("MORTO30").esgotado, 1)
            self.assertEqual([c.codigo for c in loja.ativos()], ["VIVO10"])

    def test_nao_testavel_nao_anuncia_cupom_sem_prova(self):
        self._loja_com(Cupom(codigo="BOM25", escopo_tipo="geral", percentual=25,
                             validade=time.time() + 86400))
        with Fila(self.db) as fila:
            o = oferta()
            aplicar_cupom(
                o, fila, lambda *_: None, page=object(), cfg=AutoConfig(),
                testador=lambda *_: {"estado": "nao_testavel",
                                     "desconto": None, "preco_final": None,
                                     "motivo": "verificacao_de_seguranca_visivel"})
        # Regra de 22/12 (Wallaci): sem prova no carrinho, o cupom
        # nao vai pro post -- nem so o codigo com o preco cheio.
        self.assertIsNone(o.cupom)
        self.assertIsNone(o.cupom_preco_final)
        self.assertNotIn("BOM25", montar_mensagem(o))
        with Cupons(self.db) as loja:  # nao matou o cupom
            self.assertEqual([c.codigo for c in loja.ativos()], ["BOM25"])

    def test_flag_desligada_nao_testa(self):
        self._loja_com(Cupom(codigo="BOM25", escopo_tipo="geral", percentual=25,
                             validade=time.time() + 86400))
        with Fila(self.db) as fila:
            o = oferta()
            aplicar_cupom(o, fila, lambda *_: None, page=object(),
                          cfg=AutoConfig(testar_cupom=False),
                          testador=lambda *_: self.fail("nao devia testar"))
        self.assertEqual(o.cupom, "BOM25")
        self.assertAlmostEqual(o.cupom_preco_final, 179.25)  # regra calculada

    def test_amazon_nao_testa_no_carrinho_ml(self):
        self._loja_com(Cupom(codigo="BOM25", escopo_tipo="geral", percentual=25,
                             validade=time.time() + 86400))
        with Fila(self.db) as fila:
            o = oferta(loja="amazon")
            aplicar_cupom(o, fila, lambda *_: None, page=object(),
                          cfg=AutoConfig(),
                          testador=lambda *_: self.fail("nao devia testar"))
        self.assertEqual(o.cupom, "BOM25")


if __name__ == "__main__":
    unittest.main()
