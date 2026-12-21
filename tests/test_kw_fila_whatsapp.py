"""Fila WhatsApp: postagem na frente da captura; ocupado com retry;
regressao do log 2026-12-21 17:16 (NIKE15 anunciado sem prova).

Log real: "Cupom NIKE15 nao testavel agora (campo_cupom_nao_encontrado):
anuncia so o codigo" + "WhatsApp recusou ... ocupado por outra
operacao", postadas 0. NIKE15 e da Centauro (tidd.ly): nao pode cruzar
com produto ML nem anunciar codigo sem teste provado.
"""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Stubs dos modulos reais do promos (ausentes fora do PC).
import types as _types
for _nome, _attrs in {
    "image_download": {"download": lambda *a, **k: None},
    "formatter": {"TELEGRAM_CAPTION_MAX": 1024, "TELEGRAM_TEXT_MAX": 4096, "telegram_size": lambda t: len(t)},
    "limits": {"limits": mock.Mock(get=lambda: mock.Mock(
        image_bytes=1, timeout_seconds=30))},
    "utils": {"HttpError": Exception, "open_url": None,
              "redact": lambda texto, _segredos=(): texto,
              "retry_after": None},
}.items():
    if _nome not in sys.modules:
        _mod = _types.ModuleType(_nome)
        for _k, _v in _attrs.items():
            setattr(_mod, _k, _v)
        sys.modules[_nome] = _mod

import kw_whatsapp_service as svc
from kw_auto import AutoConfig, Fila, Oferta, aplicar_cupom
from kw_cupons import Cupons

MSG_CENTAURO = ("Tenis Nike Revolution 7\nUse o Cupom: NIKE15\n"
                "Centauro\nhttps://tidd.ly/4BNqElt")


class PrioridadeTests(unittest.TestCase):
    def test_send_passa_na_frente_de_captura_esperando(self):
        fila = svc._FilaPrioritaria()
        ordem = []
        fila.acquire(2)  # captura em execucao
        def esperar(nome, prioridade):
            fila.acquire(prioridade)
            ordem.append(nome)
            fila.release()
        threads = [threading.Thread(target=esperar, args=("captura2", 2)),
                   threading.Thread(target=esperar, args=("send", 0)),
                   threading.Thread(target=esperar, args=("captura3", 2))]
        for t in threads:
            t.start()
            time.sleep(0.05)  # garante ordem de chegada na fila
        fila.release()
        for t in threads:
            t.join(5)
        self.assertEqual(ordem[0], "send")
        self.assertEqual(sorted(ordem[1:]), ["captura2", "captura3"])

    def test_prioridade_por_cmd(self):
        self.assertLess(svc._prioridade("send"),
                        svc._prioridade("coupon-history"))


class OcupadoRetryTests(unittest.TestCase):
    def _canal(self, respostas):
        import notifiers
        worker = mock.Mock()
        worker.request.side_effect = respostas
        canal = notifiers.BaileysWhatsAppChannel(
            "120363000000000000@g.us", worker=worker)
        return canal, worker

    def test_ocupado_espera_e_tenta_de_novo(self):
        canal, worker = self._canal([
            {"ok": False, "error": "WhatsApp está ocupado por outra operação"},
            {"ok": True, "message_id": "fake-1"}])
        with mock.patch("time.sleep", return_value=None), \
                mock.patch("kw_whatsapp_service.cliente_se_disponivel",
                           return_value=None):
            resultado = canal.send("oferta")
        self.assertTrue(resultado.ok)
        self.assertEqual(worker.request.call_count, 2)

    def test_incerto_nunca_repete(self):
        canal, worker = self._canal([
            {"ok": False, "uncertain": True,
             "error": "WhatsApp está ocupado por outra operação"}])
        with mock.patch("time.sleep", return_value=None):
            resultado = canal.send("oferta")
        self.assertFalse(resultado.ok)
        self.assertEqual(worker.request.call_count, 1)


class Nike15RegressaoTests(unittest.TestCase):
    def test_nike15_nao_anuncia_em_produto_ml_sem_prova(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "kw_auto.db"
            with Cupons(db) as loja:
                loja.registrar_texto(MSG_CENTAURO, fonte="xet",
                                     capturado_em=time.time())
            oferta = Oferta(
                titulo="Fone de Ouvido Bluetooth QCY HT08 MeloBuds Pro",
                url="https://www.mercadolivre.com.br/fone/p/MLB111",
                preco=296.99, preco_antigo=437.0, nota=4.8, vendidos=10000,
                link_afiliado="https://meli.la/abc123")
            logs = []
            aplicar_cupom(
                oferta, Fila(db), logs.append, page=object(),
                cfg=AutoConfig(),
                testador=lambda *_: {
                    "estado": "nao_testavel", "desconto": None,
                    "motivo": "campo_cupom_nao_encontrado"})
            self.assertIsNone(oferta.cupom)
            self.assertFalse(any("anuncia so o codigo" in linha
                                 for linha in logs))


if __name__ == "__main__":
    unittest.main()
