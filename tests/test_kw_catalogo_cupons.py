from datetime import datetime
from pathlib import Path
import tempfile
import time
import unittest

import kw_catalogo
import kw_cupons
from kw_auto import AutoConfig, Fila, Oferta, aplicar_cupom, montar_mensagem, score_qualidade
from kw_cupons import Cupom, Cupons, parse_cupons

AGORA = datetime(2026, 12, 21, 15, 0).timestamp()


def oferta(**kw):
    base = dict(titulo="Fone Bluetooth JBL Tune", url="https://www.mercadolivre.com.br/fone/p/MLB1",
                preco=239.0, preco_antigo=399.0, nota=4.8, vendidos=500,
                link_afiliado="https://meli.la/abc123")
    base.update(kw)
    return Oferta(**base)


class CatalogoTests(unittest.TestCase):
    def test_detecta_marca_preferencial(self):
        achado = kw_catalogo.detectar("Fone Bluetooth JBL Tune 520")
        self.assertEqual(achado["categoria"], "Áudio")
        self.assertEqual(achado["prioridade"], "alta")
        self.assertEqual(achado["marca"], "JBL")

    def test_compativel_nao_conta_marca(self):
        achado = kw_catalogo.detectar("Fone Bluetooth compativel com JBL")
        self.assertIsNone(achado["marca"])

    def test_marca_preferencial_sobe_score(self):
        com_marca = score_qualidade(oferta())
        sem_marca = score_qualidade(oferta(titulo="Fone Bluetooth X9 Pro"))
        fora = score_qualidade(oferta(titulo="Produto qualquer sem categoria"))
        self.assertGreater(com_marca, sem_marca)
        self.assertGreater(sem_marca, fora)

    def test_otimo_preco_sem_prova_monitora_nao_publica(self):
        # Curadoria nova: TV e "somente otimo preco" (minimo 85);
        # sem historico/comparacao, preco riscado nao prova e monitora.
        from kw_auto import avaliar_curadoria
        tv = oferta(titulo="Smart TV Samsung 55 4K", preco=1800.0,
                    preco_antigo=2400.0)  # 25% OFF
        av = avaliar_curadoria(tv, AutoConfig())
        self.assertEqual(av["prioridade"], "otimo_preco")
        self.assertEqual(av["estado"], "monitorar")
        self.assertIsNone(tv.motivo_recusa(AutoConfig()))

    def test_buscas_derivadas_rodizio_limitado(self):
        rodada0 = kw_catalogo.gerar_buscas(0, limite=6)
        rodada1 = kw_catalogo.gerar_buscas(1, limite=6)
        self.assertEqual(len(rodada0), 6)
        self.assertTrue(any("JBL" in b or "Nike" in b or "Adidas" in b
                            for b in rodada0))
        self.assertNotEqual(rodada0, rodada1)
        self.assertGreater(len(kw_catalogo.todas_as_buscas()), 100)


class ParserCupomTests(unittest.TestCase):
    def test_canal_oficial(self):
        cupons = parse_cupons(
            "🎟️ PRECOSPECIALML 👉 25% OFF\n"
            "Compra mínima: R$1 | Desconto máx: R$500\n"
            "Válido até 01.01, enquanto durarem os estoques, em produtos elegíveis.\n"
            "https://bit.ly/exemplo", fonte="canal", agora=AGORA)
        self.assertEqual(len(cupons), 1)
        c = cupons[0]
        self.assertEqual(c.codigo, "PRECOSPECIALML")
        self.assertEqual(c.percentual, 25.0)
        self.assertEqual(c.compra_minima, 1.0)
        self.assertEqual(c.desconto_maximo, 500.0)
        self.assertEqual(datetime.fromtimestamp(c.validade).month, 1)
        self.assertEqual(datetime.fromtimestamp(c.validade).year, 2027)

    def test_cupomnahora30(self):
        cupons = parse_cupons(
            "🎟️ CUPOMNAHORA30 👉 30% OFF\nCompra mínima: R$1 | Desconto máx: R$500\n"
            "Válido até 05.01", agora=AGORA)
        self.assertEqual(cupons[0].codigo, "CUPOMNAHORA30")
        self.assertEqual(cupons[0].percentual, 30.0)

    def test_grupo_dois_codigos_curtos(self):
        codigos = [c.codigo for c in parse_cupons(
            "🔥 Fone Bluetooth\nDe R$ 399 por R$ 239 no Pix\n"
            "Use o Cupom: MELITO ou ICMELI 🎟️")]
        self.assertEqual(codigos, ["MELITO", "ICMELI"])
        codigos = [c.codigo for c in parse_cupons("Use o Cupom: ICMELI 🎟️ + Selecione Pix, válido em todo o site do Mercado Livre")]
        self.assertEqual(codigos, ["ICMELI"])

    def test_anti_invencao(self):
        self.assertEqual(parse_cupons("Use o cupom abaixo e aproveite"), [])
        self.assertEqual(parse_cupons("cupom exclusivo do grupo, corre"), [])
        self.assertEqual(parse_cupons("Sem cupom hoje, só desconto no Pix"), [])


class TabelaECruzamentoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_dedup_e_expiracao(self):
        with Cupons(self.db) as loja:
            loja.registrar_texto("Use o Cupom: MELITO", fonte="grupo")
            loja.registrar_texto("🎟️ MELITO 👉 20% OFF\nVálido até 01.01", fonte="canal")
            ativos = loja.ativos(agora=AGORA)
            self.assertEqual(len(ativos), 1)
            self.assertEqual(ativos[0].percentual, 20.0)
            loja.registrar(Cupom(codigo="VELHO10", escopo_tipo="geral", percentual=10,
                                 validade=AGORA - 3600))
            self.assertEqual([c.codigo for c in loja.ativos(agora=AGORA)],
                             ["MELITO"])
            self.assertEqual(loja.expirar_vencidos(agora=AGORA), 1)
            self.assertTrue(loja.desativar("MELITO"))
            self.assertEqual(loja.ativos(agora=AGORA), [])

    def test_cruzamento_valido_entra_expirado_e_minima_nao(self):
        with Fila(self.db) as fila, Cupons(self.db) as loja:
            loja.registrar(Cupom(codigo="BOM25", escopo_tipo="geral", percentual=25,
                                 compra_minima=1, desconto_maximo=500,
                                 validade=AGORA + 86400))
            o = oferta()
            aplicar_cupom(o, fila, lambda *_: None)
            self.assertEqual(o.cupom, "BOM25")
            self.assertAlmostEqual(o.cupom_preco_final, 179.25)
            texto = montar_mensagem(o)
            self.assertIn("Use o cupom *BOM25* no carrinho", texto)
            self.assertIn("R$ 179,25", texto)

            loja.desativar("BOM25")
            loja.registrar(Cupom(codigo="MINIMO500", escopo_tipo="geral", percentual=30,
                                 compra_minima=500, validade=AGORA + 86400))
            o2 = oferta(cupom=None, cupom_preco_final=None)
            aplicar_cupom(o2, fila, lambda *_: None)
            self.assertIsNone(o2.cupom)
            self.assertNotIn("Cupom", montar_mensagem(o2))

    def test_cupom_sem_percentual_anuncia_codigo_sem_preco_final(self):
        with Fila(self.db) as fila, Cupons(self.db) as loja:
            loja.registrar_texto("Use o Cupom: ICMELI 🎟️ + Selecione Pix, válido em todo o site do Mercado Livre",
                                 fonte="grupo")
            o = oferta()
            aplicar_cupom(o, fila, lambda *_: None)
            self.assertEqual(o.cupom, "ICMELI")
            self.assertIsNone(o.cupom_preco_final)
            self.assertIn("Use o cupom *ICMELI* no carrinho", montar_mensagem(o))

    def test_bonus_cupom_sobe_na_fila(self):
        with Fila(self.db) as fila, Cupons(self.db) as loja:
            loja.registrar(Cupom(codigo="BOM25", escopo_tipo="geral", percentual=25,
                                 validade=time.time() + 86400))
            fila.adicionar(oferta(url="https://www.mercadolivre.com.br/a/p/MLB1"))
            fila.adicionar(oferta(
                titulo="Caixa de Som Bluetooth Edifier",
                url="https://www.mercadolivre.com.br/b/p/MLB2",
                preco=900.0, preco_antigo=1000.0))  # desconto fraco
            pendentes = fila.pendentes()
            self.assertEqual(pendentes[0].titulo, "Fone Bluetooth JBL Tune")


if __name__ == "__main__":
    unittest.main()
