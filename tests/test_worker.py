import sys
import time
import unittest
from pathlib import Path

from tests import helpers  # noqa: F401
from notifiers import BaileysWhatsAppChannel, BaileysWorker

HERE = Path(__file__).resolve().parent


def make_worker(mode="ok", **kwargs):
    worker = BaileysWorker(
        workdir=HERE,
        command=[sys.executable, "fake_worker.py", mode],
        ready_timeout=5,
        request_timeout=kwargs.pop("request_timeout", 5),
        **kwargs,
    )
    return worker


class WorkerTests(unittest.TestCase):
    def run_with_mode(self, mode, fn, **kwargs):
        worker = make_worker(mode, **kwargs)
        try:
            return fn(worker)
        finally:
            worker.close()

    def test_roundtrip_reuses_one_connection(self):
        def fn(worker):
            first = worker.request({"cmd": "send", "to": "1@g.us", "text": "um"})
            pid = worker._proc.pid
            second = worker.request({"cmd": "send", "to": "1@g.us", "text": "dois"})
            return first, second, pid, worker._proc.pid
        first, second, pid1, pid2 = self.run_with_mode("ok", fn)
        self.assertTrue(first["ok"]) and self.assertEqual(first["echo"], "um")
        self.assertEqual(second["echo"], "dois")
        self.assertEqual(pid1, pid2)  # mesma conexão, sem reabrir

    def test_not_paired_returns_clear_error(self):
        result = self.run_with_mode("not_paired", lambda w: w.request({"cmd": "send", "to": "1@g.us", "text": "x"}))
        self.assertFalse(result["ok"])
        self.assertIn("não pareada", result["error"])

    def test_noise_on_stdout_is_ignored(self):
        result = self.run_with_mode("noise", lambda w: w.request({"cmd": "send", "to": "1@g.us", "text": "x"}))
        self.assertTrue(result["ok"])

    def test_utf8_roundtrip(self):
        text = "Promo\u00e7\u00e3o de caf\u00e9 \U0001f525"
        result = self.run_with_mode("ok", lambda w: w.request({"cmd": "send", "to": "1@g.us", "text": text}))
        self.assertEqual(result["echo"], text)

    def test_restarts_after_crash(self):
        def fn(worker):
            worker.request({"cmd": "send", "to": "1@g.us", "text": "a"})
            worker._proc.kill()
            worker._proc.wait()
            return worker.request({"cmd": "send", "to": "1@g.us", "text": "b"})
        self.assertTrue(self.run_with_mode("ok", fn)["ok"])

    def test_worker_exits_after_reading_request(self):
        def send(worker):
            result = worker.request({"cmd": "send", "to": "1@g.us", "text": "test"})
            self.assertEqual(worker._next_id, 1)
            return result
        result = self.run_with_mode("lost_confirmation", send)
        self.assertFalse(result["ok"])
        self.assertTrue(result["uncertain"])

    def test_timeout_does_not_hang(self):
        start = time.monotonic()
        result = self.run_with_mode("silent", lambda w: w.request({"cmd": "send", "to": "1@g.us", "text": "x"}),
                                    request_timeout=0.5)
        self.assertFalse(result["ok"])
        self.assertTrue(result["uncertain"])
        self.assertLess(time.monotonic() - start, 20)


class BaileysChannelTests(unittest.TestCase):
    class FakeWorker:
        def __init__(self, response):
            self.response = response
            self.calls = []

        def request(self, payload):
            self.calls.append(payload)
            return self.response

    def test_sends_through_worker_with_image(self):
        worker = self.FakeWorker({"ok": True, "message_id": "test-id"})
        channel = BaileysWhatsAppChannel("1@g.us", worker=worker)
        result = channel.send("texto", "https://img/x.jpg")
        self.assertTrue(result.ok)
        self.assertEqual(result.message_id, "test-id")
        self.assertEqual(worker.calls[0]["imageUrl"], "https://img/x.jpg")
        self.assertEqual(worker.calls[0]["to"], "1@g.us")

    def test_missing_message_id_is_uncertain(self):
        for identifier in (None, "", " ", [], "x" * 257):
            worker = self.FakeWorker({"ok": True, "message_id": identifier})
            result = BaileysWhatsAppChannel("1@g.us", worker=worker).send("texto")
            self.assertFalse(result.ok)
            self.assertTrue(result.uncertain)
            self.assertEqual(len(worker.calls), 1)

    def test_error_is_redacted(self):
        worker = self.FakeWorker({"ok": False, "error": "falhou com SEGREDO123"})
        channel = BaileysWhatsAppChannel("1@g.us", worker=worker, secrets=["SEGREDO123"])
        result = channel.send("texto")
        self.assertFalse(result.ok)
        self.assertNotIn("SEGREDO123", result.error)

    def test_dry_run_never_calls_worker(self):
        worker = self.FakeWorker({"ok": True})
        result = BaileysWhatsAppChannel("1@g.us", dry_run=True, worker=worker).send("oi")
        self.assertTrue(result.dry_run)
        self.assertEqual(worker.calls, [])


if __name__ == "__main__":
    unittest.main()
