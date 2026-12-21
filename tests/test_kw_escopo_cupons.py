"""Filtro por loja, link de terceiro e escopo do cupom.

Evidencia real 2026-12-21: NIKE15 (Centauro, link tidd.ly) entrou nos
ativos e PROTETORSOLAR guardou o meli.la de afiliado do grupo.
"""
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

import kw_coupons
from kw_auto import AutoConfig, Fila, Oferta, aplicar_cupom, montar_mensagem
from kw_cupons import Cupom, Cupons, cupons_compativeis

AGORA = time.time()

MSG_CENTAURO = (
    "Tênis Nike Revolution 7 Masculino\n"
    "De R$ 399 por R$ 239\n"
    "Use o Cupom: NIKE15\n"
    "Centauro\n"
    "https://tidd.ly/4BNqElt")
MSG_PROTETOR = (
    "Kit com 2 Protetor Solar Facial FPS60 Principia\n"
    "De R$ 98 por R$ 68\n"
    "Use o Cupom: PROTETORSOLAR\n"
    "Loja Oficial Principia no ML\n"
    "https://meli.la/1n1stUr")


def oferta(**kw):
    base = dict(titulo="Fone Bluetooth JBL Tune",
                url="https://www.mercadolivre.com.br/fone/p/MLB111111111",
                preco=239.0, preco_antigo=399.0, nota=4.8, vendidos=500,
                link_afiliado="https://meli.la/abc123")
    base.update(kw)
    return Oferta(**base)


class LojaEscopoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_nike15_centauro_filtrado(self):
        resultado = kw_coupons.ingest_message(
            self.db, MSG_CENTAURO, "xet", AGORA)
        self.assertEqual(resultado["loja"], "centauro")
        self.assertEqual(resultado["codigos"], [])
        self.assertEqual(resultado["ignorados"], ["NIKE15"])
        self.assertEqual(kw_coupons.list_active(self.db, AGORA), [])
        ignorados = kw_coupons.list_ignored(self.db, AGORA)
        self.assertEqual([c["codigo"] for c in ignorados], ["NIKE15"])
        self.assertEqual(ignorados[0]["link"], "")
        with Cupons(self.db) as loja:
            self.assertEqual(loja.ativos(AGORA), [])
            self.assertEqual([c.codigo for c in loja.ignorados(AGORA)],
                             ["NIKE15"])
            # Nunca cruza com produto ML, nem com contexto completo.
            self.assertEqual(cupons_compativeis(
                loja.ignorados(AGORA), 239.0, AGORA, loja="mercadolivre",
                titulo="Tênis Nike Revolution 7", categoria="Calçados",
                url="https://www.mercadolivre.com.br/tenis/p/MLB222"), [])

    def test_protetorsolar_ml_sem_link_de_terceiro(self):
        with Cupons(self.db) as loja:
            gravados = loja.registrar_texto(MSG_PROTETOR, fonte="heroi",
                                            capturado_em=AGORA)
            self.assertEqual([c.codigo for c in gravados], ["PROTETORSOLAR"])
            cupom = loja.por_codigo("PROTETORSOLAR")
            self.assertEqual(cupom.loja, "mercadolivre")
            self.assertEqual(cupom.link, "")
            self.assertEqual(cupom.escopo_tipo, "produto")
            self.assertIn("Protetor Solar", cupom.produto_titulo)
        con = sqlite3.connect(self.db)
        link = con.execute("SELECT link FROM cupons WHERE codigo = ?",
                           ("PROTETORSOLAR",)).fetchone()[0]
        con.close()
        self.assertEqual(link, "")

    def test_migracao_reclassifica_e_limpa_link_antigo(self):
        con = sqlite3.connect(self.db)
        con.execute(
            """CREATE TABLE cupons (id INTEGER PRIMARY KEY, codigo TEXT UNIQUE,
               percentual REAL, valor REAL, compra_minima REAL,
               desconto_maximo REAL, validade REAL, fonte TEXT DEFAULT '',
               link TEXT DEFAULT '', capturado_em REAL, ativo INTEGER DEFAULT 1)""")
        con.execute("INSERT INTO cupons (codigo, fonte, link, capturado_em)"
                    " VALUES ('NIKE15', 'xet', 'https://tidd.ly/4BNqElt', ?)",
                    (AGORA,))
        con.execute("INSERT INTO cupons (codigo, fonte, link, capturado_em)"
                    " VALUES ('PROTETORSOLAR', 'heroi',"
                    " 'https://meli.la/1n1stUr', ?)", (AGORA,))
        con.commit()
        con.close()
        with Cupons(self.db) as loja:
            self.assertEqual([c.codigo for c in loja.ativos(AGORA)],
                             ["PROTETORSOLAR"])
            self.assertEqual(loja.por_codigo("NIKE15").loja, "centauro")
            self.assertEqual(loja.por_codigo("NIKE15").link, "")
            self.assertEqual(loja.por_codigo("PROTETORSOLAR").link, "")

    def test_categoria_nao_cruza_fora_dela(self):
        with Cupons(self.db) as loja:
            loja.registrar_texto(
                "Use o Cupom: BELEZA20 20% OFF em beleza no Mercado Livre",
                fonte="grupo", capturado_em=AGORA)
            cupom = loja.por_codigo("BELEZA20")
            self.assertEqual((cupom.escopo_tipo, cupom.escopo_valor),
                             ("categoria", "Beleza"))
            ativos = loja.ativos(AGORA)
        self.assertEqual(cupons_compativeis(
            ativos, 200.0, AGORA, loja="mercadolivre",
            titulo="Fone Bluetooth JBL", categoria="Áudio",
            url="https://x/MLB1"), [])
        dentro = cupons_compativeis(
            ativos, 200.0, AGORA, loja="mercadolivre",
            titulo="Perfume Natura Kaiak", categoria="Beleza",
            url="https://x/MLB2")
        self.assertEqual([c.codigo for c in dentro], ["BELEZA20"])

    def test_produto_pareado_so_naquele_produto(self):
        with Cupons(self.db) as loja:
            loja.registrar_texto(MSG_PROTETOR, fonte="heroi",
                                 capturado_em=AGORA)
            ativos = loja.ativos(AGORA)
        mesmo = cupons_compativeis(
            ativos, 68.0, AGORA, loja="mercadolivre",
            titulo="Kit Protetor Solar Facial FPS 60 Principia 2 unidades",
            categoria="Beleza",
            url="https://www.mercadolivre.com.br/protetor/p/MLB999")
        self.assertEqual([c.codigo for c in mesmo], ["PROTETORSOLAR"])
        outro = cupons_compativeis(
            ativos, 68.0, AGORA, loja="mercadolivre",
            titulo="Perfume Natura Kaiak Masculino",
            categoria="Beleza",
            url="https://www.mercadolivre.com.br/perfume/p/MLB888")
        self.assertEqual(outro, [])

    def test_marca_e_loja_oficial(self):
        with Cupons(self.db) as loja:
            loja.registrar_texto(
                "Use o Cupom: PRINCIPIA10 em produtos Principia "
                "no Mercado Livre", fonte="grupo", capturado_em=AGORA)
            cupom = loja.por_codigo("PRINCIPIA10")
            self.assertEqual((cupom.escopo_tipo, cupom.escopo_valor),
                             ("marca", "Principia"))
            ativos = loja.ativos(AGORA)
        self.assertEqual(cupons_compativeis(
            ativos, 100.0, AGORA, loja="mercadolivre",
            titulo="Hidratante CeraVe", categoria="Beleza",
            url="https://x/MLB1"), [])
        self.assertEqual(len(cupons_compativeis(
            ativos, 100.0, AGORA, loja="mercadolivre",
            titulo="Serum Principia Vitamina C", categoria="Beleza",
            url="https://x/MLB2")), 1)

    def test_desconhecido_sem_teste_nao_anuncia_com_teste_decide(self):
        with Cupons(self.db) as loja:
            loja.registrar(Cupom(codigo="MISTERIO10", percentual=10,
                                 loja="mercadolivre",
                                 validade=AGORA + 86400))
        with Fila(self.db) as fila:
            o = oferta()
            aplicar_cupom(o, fila, lambda *_: None)  # sem pagina/teste
            self.assertIsNone(o.cupom)
            o2 = oferta()
            aplicar_cupom(
                o2, fila, lambda *_: None, page=object(), cfg=AutoConfig(),
                testador=lambda *_: {"estado": "pegou", "desconto": 23.9,
                                     "preco_final": None, "motivo": "ok"})
            self.assertEqual(o2.cupom, "MISTERIO10")
            # Nao pegou num produto nao mata cupom de escopo desconhecido.
            o3 = oferta(url="https://www.mercadolivre.com.br/outro/p/MLB333")
            aplicar_cupom(
                o3, fila, lambda *_: None, page=object(), cfg=AutoConfig(),
                testador=lambda *_: {"estado": "nao_pegou", "desconto": None,
                                     "preco_final": None,
                                     "motivo": "cupom_recusado"})
            self.assertIsNone(o3.cupom)
        with Cupons(self.db) as loja:
            self.assertEqual(loja.por_codigo("MISTERIO10").esgotado, 0)
            self.assertIsNotNone(loja.teste_cache(
                "MISTERIO10", "https://www.mercadolivre.com.br/outro/p/MLB333",
                agora=time.time()))

    def test_link_de_terceiro_nunca_vai_ao_post(self):
        with Cupons(self.db) as loja:
            loja.registrar_texto(MSG_PROTETOR, fonte="heroi",
                                 capturado_em=AGORA)
        with Fila(self.db) as fila:
            o = oferta(
                titulo="Kit Protetor Solar Facial FPS60 Principia",
                url="https://www.mercadolivre.com.br/protetor/p/MLB999",
                preco=68.0, preco_antigo=98.0,
                link_afiliado="https://meli.la/meu-link-kw")
            aplicar_cupom(o, fila, lambda *_: None)
            self.assertEqual(o.cupom, "PROTETORSOLAR")
            mensagem = montar_mensagem(o)
        self.assertIn("https://meli.la/meu-link-kw", mensagem)
        self.assertNotIn("1n1stUr", mensagem)
        self.assertNotIn("tidd.ly", mensagem)


if __name__ == "__main__":
    unittest.main()
