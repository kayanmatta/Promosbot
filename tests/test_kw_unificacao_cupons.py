"""Unificacao captador (kw_coupons) x motor (kw_cupons): mesma tabela."""
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

for nome in ("config", "notifiers"):
    if nome not in sys.modules:
        modulo = types.ModuleType(nome)
        sys.modules[nome] = modulo
if "tools.global_catalog" not in sys.modules:
    tools = types.ModuleType("tools")
    catalogo = types.ModuleType("tools.global_catalog")
    catalogo.CATEGORIAS = []
    tools.global_catalog = catalogo
    sys.modules.setdefault("tools", tools)
    sys.modules["tools.global_catalog"] = catalogo

import kw_coupons
import kw_cupons
from kw_auto import Fila, Oferta, aplicar_cupom


class UnificacaoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_captador_alimenta_motor(self):
        kw_coupons.ingest_message(
            self.db,
            "Use o Cupom: ICMELI 10% OFF em todo o site, compra minima R$ 159 "
            "https://www.mercadolivre.com.br/ofertas",
            "grupo teste")
        with kw_cupons.Cupons(self.db) as loja:
            ativos = loja.ativos()
        self.assertEqual([c.codigo for c in ativos], ["ICMELI"])
        self.assertEqual(ativos[0].loja, "mercadolivre")

    def test_esgotado_do_captador_mata_no_motor(self):
        kw_coupons.ingest_message(
            self.db, "Use o Cupom: MELITD no Mercado Livre", "grupo")
        kw_coupons.ingest_message(
            self.db, "❌ Cupom MELITD esgotado no Mercado Livre", "grupo")
        with kw_cupons.Cupons(self.db) as loja:
            self.assertEqual(loja.ativos(), [])
            self.assertTrue(loja.por_codigo("MELITD").esgotado)

    def test_recaptura_reativa(self):
        kw_coupons.ingest_message(
            self.db, "Use o Cupom: MELITD no Mercado Livre", "grupo")
        kw_coupons.ingest_message(
            self.db, "Cupom MELITD esgotado no Mercado Livre", "grupo")
        kw_coupons.ingest_message(
            self.db, "Voltou! Use o Cupom: MELITD no Mercado Livre", "grupo")
        with kw_cupons.Cupons(self.db) as loja:
            self.assertEqual([c.codigo for c in loja.ativos()], ["MELITD"])

    def test_colar_cupom_mesma_tabela_e_esgotado(self):
        with kw_cupons.Cupons(self.db) as loja:
            gravados = loja.registrar_texto(
                "Use o Cupom: BOM25 25% OFF", fonte="manual")
            self.assertEqual([c.codigo for c in gravados], ["BOM25"])
            loja.registrar_texto(
                "Cupom BOM25 esgotado no Mercado Livre", fonte="manual")
            self.assertEqual(loja.ativos(), [])

    def test_cupom_outra_loja_nao_entra_no_ml(self):
        kw_coupons.ingest_message(
            self.db, "Use o Cupom: AMAZ10 na Amazon", "grupo")
        oferta = Oferta(titulo="Fone JBL", url="https://x/MLB1", preco=200.0,
                        loja="mercadolivre")
        logs = []
        with Fila(self.db) as fila:
            aplicar_cupom(oferta, fila, logs.append)
        self.assertIsNone(oferta.cupom)
        self.assertTrue(any("Sem cupom" in linha for linha in logs))

    def test_cupom_capturado_entra_no_post(self):
        kw_coupons.ingest_message(
            self.db,
            "Use o Cupom: ICMELI 10% OFF em todo o site, compra minima R$ 159 "
            "https://www.mercadolivre.com.br/ofertas", "grupo")
        oferta = Oferta(titulo="Fone JBL", url="https://x/MLB1", preco=200.0,
                        loja="mercadolivre")
        logs = []
        with Fila(self.db) as fila:
            aplicar_cupom(oferta, fila, logs.append)
        self.assertEqual(oferta.cupom, "ICMELI")
        self.assertEqual(oferta.cupom_preco_final, 180.0)

    def test_migracao_banco_so_captador(self):
        con = sqlite3.connect(self.db)
        con.execute("""CREATE TABLE cupons (id INTEGER PRIMARY KEY,
            codigo TEXT UNIQUE, percentual REAL, valor REAL,
            compra_minima REAL, desconto_maximo REAL, validade REAL,
            validade_texto TEXT, fonte TEXT DEFAULT '', link TEXT DEFAULT '',
            loja TEXT, capturado_em REAL, expirado_em REAL,
            ativo INTEGER DEFAULT 1)""")
        agora = time.time()
        con.execute("INSERT INTO cupons(codigo, fonte, capturado_em, expirado_em)"
                    " VALUES ('MORTO1', 'g', ?, ?), ('VIVO1', 'g', ?, NULL)",
                    (agora - 3600, agora - 1800, agora - 3600))
        con.commit(); con.close()
        with kw_cupons.Cupons(self.db) as loja:
            self.assertEqual([c.codigo for c in loja.ativos()], ["VIVO1"])


if __name__ == "__main__":
    unittest.main()
