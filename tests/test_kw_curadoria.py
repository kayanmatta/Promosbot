"""Curadoria comercial nova (2026-12-21): score 0-100, eliminatorios,
prioridades definitivas, monitorar, historico e desconto artificial."""
from collections import Counter
from pathlib import Path
import tempfile
import time
import unittest

import kw_auto
from kw_auto import (AutoConfig, Fila, Oferta, _enfileirar_lote,
                     avaliar_curadoria, desconto_minimo_categoria,
                     score_qualidade)

AGORA = 1_800_000_000


def oferta(titulo, preco, antigo, **kw):
    base = dict(titulo=titulo,
                url="https://www.mercadolivre.com.br/p/MLB12345678",
                preco=preco, preco_antigo=antigo)
    base.update(kw)
    return Oferta(**base)


class CalibragemTests(unittest.TestCase):
    def test_exemplos_do_operador(self):
        filtro = oferta("Filtro de Linha 6 Tomadas Extensão 1m", 21, 59,
                        fonte_grupo="xet")
        av = avaliar_curadoria(filtro)
        self.assertEqual(av["estado"], "descartar")
        self.assertIn("acessorio_generico_bloqueado", av["eliminatorios"])

        for titulo, preco, antigo in (
                ("Creatina Integralmedica 300g", 35.54, 80.80),
                ("Air Fryer Britânia 12L", 359.10, 835.0),
                ("Hidratante CeraVe 473ml", 92.99, 143.0)):
            av = avaliar_curadoria(oferta(
                titulo, preco, antigo, nota=4.8, vendidos=5000,
                fonte_aba="todas"))
            self.assertEqual(av["estado"], "publicar", titulo)
            self.assertEqual(av["prioridade"], "alta")
            self.assertGreaterEqual(av["total"], 70)

        galaxy = avaliar_curadoria(oferta(
            "Smartphone Samsung Galaxy A17", 969, 1490, nota=4.7,
            vendidos=1000, fonte_aba="todas"))
        self.assertEqual(galaxy["prioridade"], "otimo_preco")
        self.assertEqual(galaxy["score_minimo"], 85)
        self.assertEqual(galaxy["estado"], "monitorar")

        notebook = avaliar_curadoria(oferta(
            "Notebook Acer Aspire Go 15", 2499, 3599, fonte_aba="todas"))
        self.assertEqual(notebook["estado"], "monitorar")

    def test_score_0_100_criterios_e_faixas(self):
        av = avaliar_curadoria(oferta(
            "Creatina Integralmedica 300g", 35.54, 80.80, nota=4.8,
            vendidos=10000, fonte_grupo="xet", cupom="MEGA10"))
        self.assertLessEqual(av["total"], 100)
        self.assertEqual(set(av["criterios"]),
                         {"preco", "demanda", "marca", "categoria",
                          "avaliacoes", "cupom", "fontes"})
        self.assertLessEqual(av["criterios"]["preco"], 30)
        self.assertLessEqual(av["criterios"]["demanda"], 20)
        self.assertLessEqual(av["criterios"]["marca"], 15)
        self.assertLessEqual(av["criterios"]["categoria"], 15)
        self.assertLessEqual(av["criterios"]["avaliacoes"], 10)
        self.assertLessEqual(av["criterios"]["cupom"], 5)
        self.assertLessEqual(av["criterios"]["fontes"], 5)

    def test_grupo_sem_bonus_200(self):
        de_grupo = oferta("Creatina Integralmedica 300g", 35.54, 80.80,
                          fonte_grupo="xet")
        comum = oferta("Creatina Integralmedica 300g", 35.54, 80.80)
        diferenca = score_qualidade(de_grupo) - score_qualidade(comum)
        self.assertGreater(diferenca, 0)
        self.assertLessEqual(diferenca, 12.0)
        self.assertLess(score_qualidade(de_grupo), 100)

    def test_eliminatorio_nao_e_recuperado_por_score(self):
        usado = oferta("Fone Bluetooth JBL Tune Usado", 50, 400,
                       nota=5.0, vendidos=100000, fonte_grupo="xet",
                       cupom="MEGA10")
        av = avaliar_curadoria(usado)
        self.assertEqual(av["estado"], "descartar")
        self.assertIn("produto_nao_novo", av["eliminatorios"])

    def test_desconto_por_categoria(self):
        self.assertEqual(desconto_minimo_categoria(
            oferta("Console PlayStation 5", 3600, 4000)), 10)
        self.assertEqual(desconto_minimo_categoria(
            oferta("Smartphone Samsung Galaxy A17", 900, 1000)), 10)
        self.assertEqual(desconto_minimo_categoria(
            oferta("Notebook Acer Aspire", 2200, 2500)), 12)
        self.assertEqual(desconto_minimo_categoria(
            oferta("Tênis Nike Revolution", 150, 200)), 25)
        self.assertEqual(desconto_minimo_categoria(
            oferta("Garrafa Térmica Stanley 1L", 140, 200)), 30)

    def test_desconto_artificial_com_historico(self):
        historico = {"observacoes": 20, "mediana_30d": 100.0,
                     "menor_30d": 95.0}
        av = avaliar_curadoria(
            oferta("Air Fryer Britânia 5L", 98, 300, nota=4.9,
                   vendidos=10000, fonte_aba="todas"),
            historico=historico)
        self.assertTrue(av["desconto_artificial"])
        self.assertEqual(av["estado"], "monitorar")
        self.assertLessEqual(av["criterios"]["preco"], 6)

    def test_menor_preco_historico_publica_otimo_preco(self):
        historico = {"observacoes": 30, "mediana_30d": 1300.0,
                     "menor_30d": 970.0}
        av = avaliar_curadoria(
            oferta("Smartphone Samsung Galaxy A17", 969, 1490, nota=4.8,
                   vendidos=10000, fonte_aba="imbativeis",
                   cupom="MEGA10"),
            historico=historico)
        self.assertEqual(av["criterios"]["preco"], 30)
        self.assertEqual(av["estado"], "publicar")


class FilaCuradoriaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw.db"
        self.cfg = AutoConfig(db_path=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_monitorar_sobe_com_queda_e_historico_grava(self):
        logs = []
        with Fila(self.db) as fila:
            contagens = Counter()
            _enfileirar_lote(
                [oferta("Smartphone Samsung Galaxy A17", 969, 1490,
                        nota=4.7, vendidos=1000, fonte_aba="todas")],
                self.cfg, fila, contagens, [], log=logs.append)
            self.assertEqual(contagens["monitorando_na_fila"], 1)
            self.assertEqual(fila.pendentes(10), [])
            self.assertEqual(len(fila.monitorando(10)), 1)
            hist = fila.historico_precos(fila.monitorando(10)[0])
            self.assertEqual(hist["observacoes"], 1)
            self.assertEqual(hist["mediana_30d"], 969)
            # Observacoes anteriores + queda: menor preco observado
            # com demanda/cupom comprovados promove para publicar.
            monitorada = fila.monitorando(10)[0]
            for dias, preco in ((20, 1300), (10, 1250), (2, 1200)):
                fila.registrar_observacao(
                    oferta(monitorada.titulo, preco, 1490,
                           url=monitorada.url),
                    agora=time.time() - dias * 24 * 3600)
            monitorada.preco = 850.0
            monitorada.nota = 4.8
            monitorada.vendidos = 10000
            monitorada.cupom = "MEGA10"
            monitorada.fonte_aba = "imbativeis"
            fila.atualizar(monitorada)
            self.assertEqual(
                fila.reavaliar_monitorando(self.cfg, log=logs.append), 1)
            self.assertEqual(len(fila.pendentes(10)), 1)
            self.assertEqual(fila.monitorando(10), [])

    def test_comparacao_antiga_nova_nas_contagens(self):
        with Fila(self.db) as fila:
            contagens = Counter()
            _enfileirar_lote(
                [oferta("Filtro de Linha 6 Tomadas Extensão 1m", 21, 59,
                        fonte_grupo="xet"),
                 oferta("Creatina Integralmedica 300g", 35.54, 80.80,
                        nota=4.8, vendidos=5000, fonte_aba="todas")],
                self.cfg, fila, contagens, [])
            # Antiga deixava o filtro de linha entrar; nova descarta.
            self.assertEqual(contagens["curadoria_antiga_entrariam"], 2)
            self.assertEqual(contagens["curadoria_nova_publicar"], 1)
            self.assertEqual(contagens["curadoria_nova_descartar"], 1)
            self.assertEqual(len(fila.pendentes(10)), 1)

    def test_limpar_fila_mantem_historico(self):
        with Fila(self.db) as fila:
            contagens = Counter()
            _enfileirar_lote(
                [oferta("Smartphone Samsung Galaxy A17", 969, 1490,
                        nota=4.7, vendidos=1000, fonte_aba="todas")],
                self.cfg, fila, contagens, [])
            removidas = fila.limpar_fila()
            self.assertEqual(removidas["monitorando"], 1)
            hist = fila.historico_precos(
                oferta("Smartphone Samsung Galaxy A17", 969, 1490))
            self.assertEqual(hist["observacoes"], 1)


if __name__ == "__main__":
    unittest.main()
