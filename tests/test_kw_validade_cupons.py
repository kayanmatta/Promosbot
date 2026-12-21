"""Validade/TTL de cupons: parser, expiracao, recaptura e prioridade."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest

for nome in ("config", "notifiers"):
    sys.modules.setdefault(nome, types.ModuleType(nome))
if "tools.global_catalog" not in sys.modules:
    tools = types.ModuleType("tools")
    catalogo = types.ModuleType("tools.global_catalog")
    catalogo.CATEGORIAS = []
    tools.global_catalog = catalogo
    sys.modules.setdefault("tools", tools)
    sys.modules["tools.global_catalog"] = catalogo

import kw_coupons
import kw_cupons
from kw_cupons import Cupom, Cupons, parse_cupons

TZ = timezone(timedelta(hours=-3))
AGORA = datetime(2026, 12, 21, 16, 49, tzinfo=TZ).timestamp()
OFICIAL = (
    "Afiliados e Criadores Mercado Livre Brasil\n"
    "🎟️ PRECOSPECIALML 👉 25% OFF\n"
    "Compra mínima: R$1 | Desconto máx: R$500\n"
    "Válido até 01.01, enquanto durarem os estoques, em produtos elegíveis.\n"
    "https://bit.ly/exemplo1\n"
    "🎟️ CUPOMNAHORA30 👉 30% OFF\n"
    "Compra mínima: R$1 | Desconto máx: R$500\n"
    "Válido até 05.01, enquanto durarem os estoques, em produtos elegíveis.\n"
    "https://bit.ly/exemplo2"
)


class ParserValidadeTests(unittest.TestCase):
    def test_canal_oficial_dois_cupons_regras_separadas(self):
        cupons = {c.codigo: c for c in parse_cupons(OFICIAL, agora=AGORA)}
        self.assertEqual(set(cupons), {"PRECOSPECIALML", "CUPOMNAHORA30"})
        self.assertEqual(cupons["PRECOSPECIALML"].percentual, 25)
        self.assertEqual(cupons["CUPOMNAHORA30"].percentual, 30)
        for codigo, dia in (("PRECOSPECIALML", 1), ("CUPOMNAHORA30", 5)):
            validade = datetime.fromtimestamp(cupons[codigo].validade, TZ)
            self.assertEqual((validade.day, validade.month, validade.year),
                             (dia, 1, 2027))
            self.assertEqual(cupons[codigo].compra_minima, 1)
            self.assertEqual(cupons[codigo].desconto_maximo, 500)

    def test_captador_canal_oficial(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "kw_auto.db"
            resultado = kw_coupons.ingest_message(
                db, OFICIAL, "canal oficial", captured_at=AGORA)
            self.assertEqual(set(resultado["codigos"]),
                             {"PRECOSPECIALML", "CUPOMNAHORA30"})
            with Cupons(db) as loja:
                preco = loja.por_codigo("PRECOSPECIALML")
                hora = loja.por_codigo("CUPOMNAHORA30")
            self.assertEqual(datetime.fromtimestamp(preco.validade, TZ).year, 2027)
            self.assertEqual(datetime.fromtimestamp(hora.validade, TZ).day, 5)

    def test_formatos_de_validade(self):
        casos = {
            "Use o Cupom: HOJE10 10% OFF, termina hoje": (21, 12, 2026),
            "Use o Cupom: HOJE10 10% OFF, só hoje": (21, 12, 2026),
            "Use o Cupom: DATA10 10% OFF válido até 05/01": (5, 1, 2027),
            "Use o Cupom: DATA10 10% OFF validade até 23/12/26": (23, 12, 2026),
            "Use o Cupom: DATA10 10% OFF expira em 2026-12-24": (24, 12, 2026),
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                cupom = parse_cupons(texto, agora=AGORA)[0]
                validade = datetime.fromtimestamp(cupom.validade, TZ)
                self.assertEqual(
                    (validade.day, validade.month, validade.year), esperado)

    def test_valor_fixo_minima_e_teto(self):
        cupom = parse_cupons(
            "Use o Cupom: FIXO40 R$ 40 OFF em compras acima de R$ 399, "
            "limite de R$ 40, válido até 23/12", agora=AGORA)[0]
        self.assertEqual(cupom.valor, 40)
        self.assertEqual(cupom.compra_minima, 399)
        self.assertEqual(cupom.desconto_maximo, 40)


class TtlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_grupo_sem_data_expira_48h_e_recaptura_renova(self):
        with Cupons(self.db) as loja:
            loja.registrar_texto(
                "Kit Principia de R$ 98 por R$ 68\n"
                "Use o Cupom: PROTETORSOLAR\nLoja Oficial no Mercado Livre",
                fonte="grupo", capturado_em=AGORA)
            cupom = loja.por_codigo("PROTETORSOLAR")
            self.assertIsNone(cupom.validade)
            self.assertEqual(cupom.expira_em(), AGORA + 48 * 3600)
            self.assertEqual([c.codigo for c in loja.ativos(AGORA + 47 * 3600)],
                             ["PROTETORSOLAR"])
            self.assertEqual(loja.ativos(AGORA + 49 * 3600), [])
            self.assertEqual(loja.expirar_vencidos(AGORA + 49 * 3600), 1)

            # Reapareceu depois: renova ultima-visto, preserva 1a captura.
            loja.registrar_texto(
                "Use o Cupom: PROTETORSOLAR no Mercado Livre",
                fonte="grupo", capturado_em=AGORA + 50 * 3600)
            cupom = loja.por_codigo("PROTETORSOLAR")
            self.assertEqual(cupom.capturado_em, AGORA)
            self.assertEqual(cupom.ultimo_visto_em, AGORA + 50 * 3600)
            self.assertEqual([c.codigo for c in loja.ativos(AGORA + 97 * 3600)],
                             ["PROTETORSOLAR"])

    def test_ttl_configuravel(self):
        cupom = Cupom(codigo="SEMVAL10", capturado_em=AGORA,
                      ultimo_visto_em=AGORA)
        self.assertTrue(cupom.vigente(AGORA + 11 * 3600, ttl_horas=12))
        self.assertFalse(cupom.vigente(AGORA + 13 * 3600, ttl_horas=12))

    def test_historico_antigo_nao_ressuscita_esgotado(self):
        with Cupons(self.db) as loja:
            loja.registrar_texto("Use o Cupom: MELITD no Mercado Livre",
                                 fonte="grupo", capturado_em=AGORA)
            loja.registrar_texto("❌ Cupom MELITD esgotado no Mercado Livre",
                                 fonte="grupo", capturado_em=AGORA + 3600)
            # Mensagem antiga relida no historico nao reativa.
            loja.registrar_texto("Use o Cupom: MELITD no Mercado Livre",
                                 fonte="grupo", capturado_em=AGORA + 1800)
            self.assertEqual(loja.ativos(AGORA + 3700), [])
            # Mensagem nova valida reativa e renova.
            loja.registrar_texto("Voltou: Use o Cupom: MELITD no Mercado Livre",
                                 fonte="grupo", capturado_em=AGORA + 7200)
            self.assertEqual([c.codigo for c in loja.ativos(AGORA + 7300)],
                             ["MELITD"])

    def test_migracao_sem_ultimo_visto(self):
        con = sqlite3.connect(self.db)
        con.execute("""CREATE TABLE cupons (id INTEGER PRIMARY KEY,
            codigo TEXT UNIQUE, percentual REAL, valor REAL,
            compra_minima REAL, desconto_maximo REAL, validade REAL,
            fonte TEXT DEFAULT '', link TEXT DEFAULT '',
            capturado_em REAL NOT NULL, ativo INTEGER DEFAULT 1)""")
        con.execute("INSERT INTO cupons(codigo, capturado_em) VALUES ('NIKE15', ?)",
                    (AGORA,))
        con.commit(); con.close()
        with Cupons(self.db) as loja:
            cupom = loja.por_codigo("NIKE15")
            self.assertEqual(cupom.ultimo_visto_em, AGORA)
            self.assertEqual([c.codigo for c in loja.ativos(AGORA + 3600)],
                             ["NIKE15"])


class PrioridadeTests(unittest.TestCase):
    def test_perto_de_expirar_perde_prioridade_e_expirado_fora(self):
        perto = Cupom(codigo="PERTO20", percentual=20, capturado_em=AGORA,
                      ultimo_visto_em=AGORA, validade=AGORA + 2 * 3600)
        longe = Cupom(codigo="LONGE20", percentual=20, capturado_em=AGORA,
                      ultimo_visto_em=AGORA, validade=AGORA + 10 * 86400)
        morto = Cupom(codigo="MORTO30", percentual=30,
                      capturado_em=AGORA - 100 * 3600,
                      ultimo_visto_em=AGORA - 100 * 3600)
        compativeis = kw_cupons.cupons_compativeis(
            [perto, longe, morto], 200, agora=AGORA)
        self.assertEqual([c.codigo for c in compativeis],
                         ["LONGE20", "PERTO20"])
        self.assertLess(kw_cupons.bonus_cupom([perto], 200, AGORA),
                        kw_cupons.bonus_cupom([longe], 200, AGORA))


if __name__ == "__main__":
    unittest.main()
