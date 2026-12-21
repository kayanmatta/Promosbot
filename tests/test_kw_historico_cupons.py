"""Historico recente de cupons: marca d'agua, dedup, esgotado, janela."""
import sys
import tempfile
import types
import unittest
from pathlib import Path

for nome in ("config", "notifiers"):
    if nome not in sys.modules:
        sys.modules[nome] = types.ModuleType(nome)
if not hasattr(sys.modules["notifiers"], "BaileysWorker"):
    sys.modules["notifiers"].BaileysWorker = object

import kw_coupon_groups
import kw_cupons

AGORA = 1_800_000_000
GRUPO = "120363000000000000@g.us"


class FakeWorker:
    def __init__(self, mensagens=None, erro=None, **_kw):
        self.mensagens = mensagens or []
        self.erro = erro
        self.pedidos = []

    def request(self, payload):
        self.pedidos.append(payload)
        if self.erro:
            return {"ok": False, "error": self.erro}
        return {"ok": True, "messages": self.mensagens}

    def close(self):
        pass


def msg(mid, texto, quando):
    return {"group": GRUPO, "message_id": mid, "text": texto,
            "captured_at": quando, "source": "history"}


class HistoricoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kw_auto.db"
        with kw_coupon_groups._database(self.db) as con:
            con.execute(
                "INSERT INTO coupon_groups(token, group_id, name, selected)"
                " VALUES (?, ?, 'xet teste', 1)", ("a" * 24, GRUPO))

    def tearDown(self):
        self.tmp.cleanup()

    def capturar(self, mensagens, **kw):
        worker = FakeWorker(mensagens)
        resultado = kw_coupon_groups.capture_groups(
            self.db, agora=AGORA,
            worker_factory=lambda **_kw: worker, **kw)
        return resultado, worker

    def test_historico_traz_cupom_antigo(self):
        resultado, worker = self.capturar([
            msg("1", "Kit Principia De R$ 98 por R$ 68\n"
                     "Use o Cupom: PROTETORSOLAR", AGORA - 420),
        ])
        self.assertTrue(resultado["ok"])
        self.assertEqual(resultado["codigos"], ["PROTETORSOLAR"])
        self.assertEqual(resultado["por_grupo"][0]["novos"], 1)
        pedido = worker.pedidos[0]
        self.assertEqual(pedido["cmd"], "coupon-history")
        self.assertTrue(pedido["historico"])
        with kw_cupons.Cupons(self.db) as loja:
            self.assertEqual([c.codigo for c in loja.ativos(AGORA)],
                             ["PROTETORSOLAR"])

    def test_marca_dagua_nao_reprocessa(self):
        mensagens = [msg("1", "Use o Cupom: PROTETORSOLAR", AGORA - 420),
                     msg("2", "oferta sem cupom", AGORA - 60)]
        self.capturar(mensagens)
        resultado, worker = self.capturar(mensagens)
        self.assertEqual(resultado["mensagens_lidas"], 0)
        self.assertEqual(resultado["capturados"], 0)
        self.assertEqual(worker.pedidos[0]["desde"][GRUPO], AGORA - 60)

    def test_duplicada_e_conhecido(self):
        self.capturar([msg("1", "Use o Cupom: ICMELI", AGORA - 300)])
        resultado, _ = self.capturar([
            msg("2", "Use o Cupom: ICMELI", AGORA - 200),
            msg("2", "Use o Cupom: ICMELI", AGORA - 200),
            msg("3", "Use o Cupom: MELITO", AGORA - 100),
        ])
        stats = resultado["por_grupo"][0]
        self.assertEqual(stats["mensagens"], 2)
        self.assertEqual(stats["conhecidos"], 1)
        self.assertEqual(stats["novos"], 1)

    def test_esgotado_no_historico_mata(self):
        resultado, _ = self.capturar([
            msg("1", "Use o Cupom: MELITD no Mercado Livre", AGORA - 300),
            msg("2", "❌ Cupom MELITD esgotado", AGORA - 100),
        ])
        self.assertEqual(resultado["por_grupo"][0]["esgotados"], 1)
        with kw_cupons.Cupons(self.db) as loja:
            self.assertEqual(loja.ativos(AGORA), [])

    def test_fora_da_janela_ignora(self):
        resultado, _ = self.capturar([
            msg("1", "Use o Cupom: VELHO1", AGORA - 49 * 3600),
            msg("2", "Use o Cupom: NOVO1", AGORA - 3600),
        ])
        self.assertEqual(resultado["codigos"], ["NOVO1"])
        self.assertEqual(resultado["mensagens_lidas"], 1)

    def test_sessao_ocupada_erro_legivel_e_status(self):
        worker = FakeWorker(erro="WhatsApp está ocupado por outra operação")
        resultado = kw_coupon_groups.capture_groups(
            self.db, agora=AGORA, worker_factory=lambda **_kw: worker)
        self.assertFalse(resultado["ok"])
        self.assertIn("ocupada", resultado["erro"])
        status = kw_coupon_groups.group_status(self.db)
        self.assertIn("ocupada", status["captador"]["ultimo_erro"])
        self.assertIn("ocupada", status["grupos"][0]["ultimo_erro"])

    def test_status_persistido(self):
        self.capturar([msg("1", "Use o Cupom: PROTETORSOLAR", AGORA - 60)])
        status = kw_coupon_groups.group_status(self.db)
        self.assertEqual(status["captador"]["ultimo_cupom"], "PROTETORSOLAR")
        self.assertEqual(status["captador"]["ultima_mensagem_em"], AGORA - 60)
        self.assertEqual(status["grupos"][0]["ultima_mensagem_em"], AGORA - 60)


if __name__ == "__main__":
    unittest.main()
