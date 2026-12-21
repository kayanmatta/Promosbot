"""Servico unico do WhatsApp: fila serial, cliente, recuperacao.

Fakes no lugar do worker node: nenhum WhatsApp de verdade, nenhuma
postagem. O servico sobe em 127.0.0.1 porta efemera num diretorio
temporario.
"""
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import kw_whatsapp_service as svc

GRUPO = "120363000000000000@g.us"
GRUPO2 = "120363000000000001@g.us"
DESTINO = "120363000000000002@g.us"


class FakeWorker:
    """Worker falso: registra pedidos, concorrencia e fechamentos."""

    def __init__(self, fabrica, *, allowed_targets=(),
                 allowed_coupon_groups=(), **_kw):
        self.fabrica = fabrica
        self.allowed_targets = list(allowed_targets)
        self.allowed_coupon_groups = list(allowed_coupon_groups)
        self.pedidos = []
        self.fechado = False
        self.morto = False
        fabrica.eventos.append(("criado", self))

    def _alive(self):
        return not self.fechado and not self.morto

    def close(self):
        if not self.fechado:
            self.fechado = True
            self.fabrica.eventos.append(("fechado", self))

    def request(self, payload):
        with self.fabrica.trava:
            self.fabrica.dentro += 1
            self.fabrica.max_dentro = max(self.fabrica.max_dentro,
                                          self.fabrica.dentro)
        try:
            self.pedidos.append(payload)
            if self.fabrica.atraso:
                time.sleep(self.fabrica.atraso)
            resposta = self.fabrica.responder(self, payload)
            return resposta
        finally:
            with self.fabrica.trava:
                self.fabrica.dentro -= 1


class Fabrica:
    def __init__(self, responder=None, atraso=0.0):
        self.workers = []
        self.eventos = []
        self.trava = threading.Lock()
        self.dentro = 0
        self.max_dentro = 0
        self.atraso = atraso
        self._responder = responder

    def __call__(self, **kwargs):
        worker = FakeWorker(self, **kwargs)
        self.workers.append(worker)
        return worker

    def responder(self, worker, payload):
        if self._responder is not None:
            resposta = self._responder(worker, payload, len(self.workers))
            if resposta is not None:
                return resposta
        cmd = payload.get("cmd")
        if cmd == "set-allowed":
            worker.allowed_targets = list(payload.get("targets") or [])
            worker.allowed_coupon_groups = list(
                payload.get("coupon_groups") or [])
            return {"ok": True}
        if cmd == "send":
            return {"ok": True, "message_id": "fake-1"}
        if cmd == "coupon-history":
            return {"ok": True, "messages": []}
        if cmd == "coupon-groups":
            return {"ok": True, "groups": []}
        return {"ok": False, "error": "comando desconhecido"}


class ServicoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service_file = Path(self.tmp.name) / "service.json"
        self.servico = None

    def tearDown(self):
        if self.servico is not None:
            self.servico.stop()
        self.tmp.cleanup()

    def subir(self, fabrica, **kwargs):
        self.servico = svc.WhatsAppService(
            allowed_targets=[DESTINO], allowed_coupon_groups=[GRUPO],
            worker_factory=fabrica, service_file=self.service_file,
            backoff_recriacao=0, backoff_bloqueio=60,
            dormir=lambda _s: None, **kwargs).start(eager=False)
        return self.servico

    def cliente(self, **kwargs):
        cliente = svc.cliente_se_disponivel(
            service_file=self.service_file, **kwargs)
        self.assertIsNotNone(cliente)
        return cliente

    def test_fila_serial_send_e_captura_nao_intercalam(self):
        fabrica = Fabrica(atraso=0.05)
        self.subir(fabrica)
        postagem = self.cliente(allowed_targets=[DESTINO])
        captura = self.cliente(allowed_coupon_groups=[GRUPO])
        resultados = {}

        def pedir(nome, cliente, payload):
            resultados[nome] = cliente.request(payload)

        threads = [
            threading.Thread(target=pedir, args=(
                "send", postagem,
                {"cmd": "send", "to": DESTINO, "text": "oferta"})),
            threading.Thread(target=pedir, args=(
                "captura", captura,
                {"cmd": "coupon-history", "groups": [GRUPO]})),
            threading.Thread(target=pedir, args=(
                "send2", postagem,
                {"cmd": "send", "to": DESTINO, "text": "outra"})),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertTrue(all(r.get("ok") for r in resultados.values()))
        self.assertEqual(fabrica.max_dentro, 1)  # nunca dois ao mesmo tempo
        self.assertEqual(len(fabrica.workers), 1)  # um worker so

    def test_close_do_cliente_nao_mata_o_dono(self):
        fabrica = Fabrica()
        self.subir(fabrica)
        cliente = self.cliente(allowed_targets=[DESTINO])
        self.assertTrue(cliente.request(
            {"cmd": "send", "to": DESTINO, "text": "x"})["ok"])
        cliente.close()
        self.assertFalse(fabrica.workers[0].fechado)
        outro = self.cliente(allowed_coupon_groups=[GRUPO])
        self.assertTrue(outro._alive())
        self.assertTrue(outro.request(
            {"cmd": "coupon-history", "groups": [GRUPO]})["ok"])
        self.assertEqual(len(fabrica.workers), 1)
        # exit via servico e recusado: o worker e do dono
        resposta = outro.request({"cmd": "exit"})
        self.assertFalse(resposta["ok"])
        self.assertFalse(fabrica.workers[0].fechado)

    def test_token_errado_recusado(self):
        fabrica = Fabrica()
        servico = self.subir(fabrica)
        with socket.create_connection(("127.0.0.1", servico.porta),
                                      timeout=5) as conexao:
            arquivo = conexao.makefile("rwb")
            arquivo.write((json.dumps({
                "token": "token-errado-token-errado",
                "payload": {"cmd": "send", "to": DESTINO,
                            "text": "x"}}) + "\n").encode())
            arquivo.flush()
            resposta = json.loads(arquivo.readline())
        self.assertFalse(resposta["ok"])
        self.assertIn("token", resposta["error"])
        self.assertEqual(fabrica.workers, [])  # nem criou worker

    def test_arquivo_velho_ignorado(self):
        # Porta morta + pid qualquer: descoberta devolve None.
        self.service_file.write_text(json.dumps({
            "port": 1, "token": "x" * 32, "pid": 999999,
            "criado_em": 1}), encoding="utf-8")
        self.assertIsNone(svc.cliente_se_disponivel(
            service_file=self.service_file))
        # Servico vivo mas pid do arquivo nao confere: tambem ignora.
        fabrica = Fabrica()
        self.subir(fabrica)
        dados = json.loads(self.service_file.read_text(encoding="utf-8"))
        dados["pid"] += 1
        self.service_file.write_text(json.dumps(dados), encoding="utf-8")
        self.assertIsNone(svc.cliente_se_disponivel(
            service_file=self.service_file))

    def test_worker_caiu_recria_uma_vez_e_repete_captura(self):
        def responder(worker, payload, numero):
            if payload.get("cmd") == "coupon-history" and numero == 1:
                worker.morto = True
                return {"ok": False, "uncertain": False,
                        "error": "worker do WhatsApp encerrou"}
            return None

        fabrica = Fabrica(responder=responder)
        self.subir(fabrica)
        cliente = self.cliente(allowed_coupon_groups=[GRUPO])
        resposta = cliente.request(
            {"cmd": "coupon-history", "groups": [GRUPO]})
        self.assertTrue(resposta["ok"])
        self.assertEqual(len(fabrica.workers), 2)
        self.assertTrue(fabrica.workers[0].fechado)
        self.assertFalse(fabrica.workers[1].fechado)

    def test_send_incerto_nao_repete(self):
        def responder(worker, payload, numero):
            if payload.get("cmd") == "send":
                worker.morto = True
                return {"ok": False, "uncertain": True,
                        "error": "worker do WhatsApp encerrou"}
            return None

        fabrica = Fabrica(responder=responder)
        self.subir(fabrica)
        cliente = self.cliente(allowed_targets=[DESTINO])
        resposta = cliente.request(
            {"cmd": "send", "to": DESTINO, "text": "x"})
        self.assertFalse(resposta["ok"])
        self.assertTrue(resposta["uncertain"])
        envios = [p for w in fabrica.workers for p in w.pedidos
                  if p.get("cmd") == "send"]
        self.assertEqual(len(envios), 1)  # nao duplicou
        # proximo pedido sobe worker novo
        self.assertTrue(cliente.request(
            {"cmd": "coupon-groups"})["ok"])
        self.assertEqual(len(fabrica.workers), 2)

    def test_grupos_mudaram_atualiza_sem_reconectar(self):
        fabrica = Fabrica()
        self.subir(fabrica)
        cliente = self.cliente(allowed_coupon_groups=[GRUPO])
        cliente.request({"cmd": "coupon-history", "groups": [GRUPO]})
        novo = self.cliente(allowed_coupon_groups=[GRUPO, GRUPO2])
        self.assertTrue(novo.request(
            {"cmd": "coupon-history", "groups": [GRUPO, GRUPO2]})["ok"])
        self.assertEqual(len(fabrica.workers), 1)  # mesmo worker
        self.assertEqual(fabrica.workers[0].allowed_coupon_groups,
                         sorted([GRUPO, GRUPO2]))
        self.assertFalse(fabrica.workers[0].fechado)

    def test_grupos_mudaram_worker_antigo_recria_sem_dois_vivos(self):
        def responder(worker, payload, numero):
            if payload.get("cmd") == "set-allowed":
                return {"ok": False, "error": "comando desconhecido"}
            return None

        fabrica = Fabrica(responder=responder)
        self.subir(fabrica)
        cliente = self.cliente(allowed_coupon_groups=[GRUPO])
        cliente.request({"cmd": "coupon-history", "groups": [GRUPO]})
        novo = self.cliente(allowed_coupon_groups=[GRUPO2])
        self.assertTrue(novo.request(
            {"cmd": "coupon-history", "groups": [GRUPO2]})["ok"])
        self.assertEqual(len(fabrica.workers), 2)
        # antigo fechado ANTES do novo ser criado
        tipos = [tipo for tipo, _w in fabrica.eventos]
        self.assertEqual(tipos, ["criado", "fechado", "criado"])
        self.assertEqual(fabrica.workers[1].allowed_coupon_groups, [GRUPO2])
        self.assertEqual(fabrica.workers[1].allowed_targets, [DESTINO])

    def test_deslogado_bloqueia_sem_loop(self):
        def responder(worker, payload, numero):
            if payload.get("cmd") == "coupon-history":
                worker.morto = True
                return {"ok": False, "error": "session_logged_out"}
            return None

        fabrica = Fabrica(responder=responder)
        servico = self.subir(fabrica)
        cliente = self.cliente(allowed_coupon_groups=[GRUPO])
        resposta = cliente.request(
            {"cmd": "coupon-history", "groups": [GRUPO]})
        self.assertFalse(resposta["ok"])
        self.assertIn("deslogada", resposta["error"])
        # pedido seguinte: erro claro imediato, sem criar worker novo
        resposta = cliente.request(
            {"cmd": "coupon-history", "groups": [GRUPO]})
        self.assertFalse(resposta["ok"])
        self.assertIn("deslogada", resposta["error"])
        self.assertEqual(len(fabrica.workers), 1)
        status = cliente.ping()
        self.assertTrue(status["ok"])
        self.assertTrue(status["bloqueado"])
        self.assertEqual(servico.status()["grupos_captura"], 1)

    def test_substituido_bloqueia_com_erro_claro(self):
        def responder(worker, payload, numero):
            if payload.get("cmd") == "send":
                return {"ok": False, "uncertain": False,
                        "error": "session_replaced"}
            return None

        fabrica = Fabrica(responder=responder)
        self.subir(fabrica)
        cliente = self.cliente(allowed_targets=[DESTINO])
        resposta = cliente.request(
            {"cmd": "send", "to": DESTINO, "text": "x"})
        self.assertFalse(resposta["ok"])
        self.assertIn("substituida", resposta["error"])
        resposta = cliente.request(
            {"cmd": "send", "to": DESTINO, "text": "x"})
        self.assertIn("substituida", resposta["error"])
        self.assertEqual(len(fabrica.workers), 1)

    def test_servico_caiu_antes_do_despacho_cai_para_local(self):
        fabrica = Fabrica()
        servico = self.subir(fabrica)
        local = Fabrica()
        cliente = self.cliente(
            allowed_targets=[DESTINO],
            local_factory=lambda: local(allowed_targets=[DESTINO]))
        servico.stop()
        self.servico = None
        self.assertFalse(self.service_file.exists())  # shutdown limpo
        resposta = cliente.request(
            {"cmd": "send", "to": DESTINO, "text": "x"})
        self.assertTrue(resposta["ok"])
        self.assertEqual(len(local.workers), 1)
        cliente.close()
        self.assertTrue(local.workers[0].fechado)

    def test_ping_status(self):
        fabrica = Fabrica()
        self.subir(fabrica)
        cliente = self.cliente()
        status = cliente.ping()
        self.assertTrue(status["ok"])
        self.assertEqual(status["destinos"], 1)
        self.assertEqual(status["grupos_captura"], 1)
        self.assertEqual(fabrica.workers, [])  # ping nao cria worker


if __name__ == "__main__":
    unittest.main()
