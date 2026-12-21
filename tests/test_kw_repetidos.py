"""Dedup forte: produto repetido nao posta de novo (7 dias / queda 15%)."""
from collections import Counter
from pathlib import Path
import sys
import tempfile
import time
import types
import unittest

import kw_auto
from kw_auto import AutoConfig, Fila, Oferta, _enfileirar_lote, enviar, preparar

AGORA = 1_800_000_000.0


def oferta(**kw):
    base = dict(
        titulo="Tênis Nike Court Vision Low Next Nature 41 Preto",
        url="https://www.mercadolivre.com.br/tenis-nike/p/MLB123456789",
        preco=296.0, preco_antigo=599.0, nota=4.8, vendidos=1000,
        imagem="https://http2.mlstatic.com/D_Q_NP_2X_111-MLA222_012026-AB.webp")
    base.update(kw)
    return Oferta(**base)


class RepetidoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fila = Fila(Path(self.tmp.name) / "kw_auto.db")
        self.logs = []

    def tearDown(self):
        self.fila.fechar()
        self.tmp.cleanup()

    def _postar(self, o=None, quando=AGORA):
        o = o or oferta()
        self.assertTrue(self.fila.adicionar(o, agora=quando))
        o.status = "postada"
        o.postada_em = quando
        self.fila.atualizar(o)
        self.fila.registrar_postagem(o, "postada", quando)
        return o

    def test_mesmo_mlb_url_diferente_bloqueia(self):
        self._postar()
        outra = oferta(
            titulo="Tenis Nike Court Vision (outra loja)",
            url="https://produto.mercadolivre.com.br/MLB-123456789-tenis-_JM",
            imagem=None, fonte_grupo="xet | 161")
        self.assertFalse(self.fila.adicionar(
            outra, agora=AGORA + 3600, log=self.logs.append))
        self.assertTrue(any("repetido" in linha and "postado" in linha
                            for linha in self.logs))

    def test_titulo_variacao_tamanho_cor_bloqueia(self):
        self._postar()
        outra = oferta(
            titulo="Tênis Nike Court Vision Low Next Nature 42 Branco",
            url="https://www.mercadolivre.com.br/outro/p/MLB987654321",
            imagem=None)
        self.assertFalse(self.fila.adicionar(outra, agora=AGORA + 86400))

    def test_mesma_imagem_bloqueia(self):
        self._postar()
        outra = oferta(titulo="Calçado esportivo em oferta",
                       url="https://www.mercadolivre.com.br/x/p/MLB555555555")
        self.assertFalse(self.fila.adicionar(outra, agora=AGORA + 3600))

    def test_asin_amazon_url_diferente_bloqueia(self):
        self._postar(oferta(
            titulo="Echo Dot 5ª geração", loja="amazon",
            url="https://www.amazon.com.br/dp/B09B8V1LZ3", preco=300.0))
        outra = oferta(
            titulo="Echo Dot (5ª geração) com Alexa", loja="amazon",
            url="https://www.amazon.com.br/gp/product/B09B8V1LZ3?tag=x",
            preco=290.0, imagem=None)
        self.assertFalse(self.fila.adicionar(outra, agora=AGORA + 3600))

    def test_grupo_e_busca_mesmo_produto_pendente(self):
        busca = oferta()
        self.assertTrue(self.fila.adicionar(busca, agora=AGORA))
        grupo = oferta(
            titulo="Tênis Nike Court Vision Low 40 Cinza",
            url="https://produto.mercadolivre.com.br/MLB-123456789-_JM",
            imagem=None, fonte_grupo="xet | 161")
        contagens = Counter()
        _enfileirar_lote([grupo], AutoConfig(), self.fila, contagens, [],
                         log=self.logs.append)
        self.assertEqual(contagens["novas_na_fila"], 0)
        self.assertEqual(len(self.fila.pendentes()), 1)

    def test_incerta_bloqueia_e_reativar_so_a_linha(self):
        o = oferta()
        self.fila.adicionar(o, agora=AGORA)
        o.status = "incerta"
        o.postada_em = AGORA
        self.fila.atualizar(o)
        self.fila.registrar_postagem(o, "incerta", AGORA)
        # Copia nova nao entra (incerta conta como postada).
        self.assertFalse(self.fila.adicionar(
            oferta(url="https://www.mercadolivre.com.br/y/p/MLB123456789"),
            agora=AGORA + 3600))
        # Reativar apos conferir que nao chegou: so esta linha volta,
        # e copia nova continua bloqueada pela pendente.
        self.assertEqual(self.fila.reativar_incertas(), 1)
        pendentes = self.fila.pendentes()
        self.assertEqual(len(pendentes), 1)
        self.assertTrue(pendentes[0].reativada_conferida)
        self.assertIsNone(self.fila.repetido(pendentes[0],
                                             agora=AGORA + 3600))
        self.assertFalse(self.fila.adicionar(
            oferta(url="https://www.mercadolivre.com.br/z/p/MLB123456789"),
            agora=AGORA + 3600))

    def test_queda_forte_libera_com_log(self):
        self._postar()  # R$ 296
        barata = oferta(preco=240.0)  # -19%
        self.assertTrue(self.fila.adicionar(
            barata, agora=AGORA + 3600, log=self.logs.append))
        self.assertTrue(any("LIBERADO por queda" in linha
                            for linha in self.logs))

    def test_queda_fraca_e_janela_7_dias(self):
        self._postar()
        self.assertFalse(self.fila.adicionar(
            oferta(preco=270.0), agora=AGORA + 6 * 86400))  # -9%, 6 dias
        self.assertTrue(self.fila.adicionar(
            oferta(preco=270.0), agora=AGORA + 8 * 86400))  # janela vencida

    def test_backfill_postada_antiga_sem_historico(self):
        o = oferta()
        self.fila.adicionar(o, agora=AGORA)
        o.status = "postada"
        o.postada_em = AGORA
        self.fila.atualizar(o)
        self.fila.fechar()
        self.fila = Fila(Path(self.tmp.name) / "kw_auto.db")  # backfill
        self.assertFalse(self.fila.adicionar(
            oferta(url="https://www.mercadolivre.com.br/w/p/MLB123456789"),
            agora=AGORA + 3600))

    def test_preparar_pula_repetido_e_pega_proxima(self):
        self._postar()
        repetida = oferta(
            url="https://www.mercadolivre.com.br/r/p/MLB123456789",
            fonte_grupo="xet | 161")
        # Entra direto na fila (simula fila antiga/duas fontes).
        repetida.criada_em = AGORA + 10
        import json
        from dataclasses import asdict
        self.fila._con.execute(
            "INSERT INTO ofertas (url, dados, status, preco, criada_em,"
            " postada_em) VALUES (?, ?, 'pendente', ?, ?, NULL)",
            (repetida.url, json.dumps(asdict(repetida)), repetida.preco,
             repetida.criada_em))
        self.fila._con.commit()
        diferente = oferta(
            titulo="Air Fryer Mondial 5L", loja="amazon",
            url="https://www.amazon.com.br/dp/B0AAAAAAAA",
            preco=300.0, preco_antigo=500.0, imagem=None)
        self.fila.adicionar(diferente, agora=AGORA + 20)
        fake_ml = types.ModuleType("kw_ml_native")
        fake_ml.StopPilot = type("StopPilot", (Exception,), {})
        fake_ml.generate_candidate = lambda *a, **k: {}
        fake_ml.revalidate_card = lambda *a, **k: {"ok": True}
        fake_ml.parse_coupon = lambda texto: None
        fake_ml.Card = lambda **kw: types.SimpleNamespace(**kw)
        anterior = sys.modules.get("kw_ml_native")
        sys.modules["kw_ml_native"] = fake_ml
        try:
            cfg = AutoConfig(revalidar_preco=False)
            settings = types.SimpleNamespace(amazon_tag="kw-20")
            prontas = preparar(None, settings, cfg, self.fila, 1,
                               self.logs.append)
        finally:
            if anterior is None:
                sys.modules.pop("kw_ml_native", None)
            else:
                sys.modules["kw_ml_native"] = anterior
        self.assertEqual([o.titulo for o in prontas],
                         ["Air Fryer Mondial 5L"])
        self.assertTrue(any("repetido" in linha for linha in self.logs))

    def test_dry_run_nao_consome_nem_libera(self):
        o = oferta(link_afiliado="https://meli.la/abc")
        self.fila.adicionar(o, agora=AGORA)
        fake_main = types.ModuleType("main")
        fake_main.build_channels = lambda settings, dry_run: ([], None)
        anterior = sys.modules.get("main")
        sys.modules["main"] = fake_main
        try:
            postadas = enviar(types.SimpleNamespace(disclosure_text=""),
                              AutoConfig(), self.fila, [o], dry_run=True,
                              log=self.logs.append)
        finally:
            if anterior is None:
                sys.modules.pop("main", None)
            else:
                sys.modules["main"] = anterior
        self.assertEqual(postadas, 0)
        pendentes = self.fila.pendentes()
        self.assertEqual(len(pendentes), 1)
        self.assertIsNone(pendentes[0].postada_em)
        self.assertIsNone(self.fila.repetido(oferta(), agora=AGORA + 60))


if __name__ == "__main__":
    unittest.main()
