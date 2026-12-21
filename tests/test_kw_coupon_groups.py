import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from kw_coupon_groups import capture_groups, group_status, refresh_groups, save_groups
from notifiers import _SessionLease


class FakeWorker:
    responses = []
    requests = []

    def __init__(self, **kwargs):
        self.options = kwargs
        self.responses = type(self).responses
        self.requests = type(self).requests

    def request(self, payload):
        self.requests.append(payload)
        return self.responses.pop(0)

    def close(self):
        pass


class CouponGroupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "test.sqlite"
        FakeWorker.responses = []
        FakeWorker.requests = []

    def tearDown(self):
        self.temp.cleanup()

    @patch("kw_coupon_groups.BaileysWorker", FakeWorker)
    def test_refresh_returns_opaque_tokens_and_selection_saves(self):
        group_id = "123456789@g.us"
        FakeWorker.responses = [{"ok": True, "groups": [{"id": group_id, "name": "Promo"}]}]
        result = refresh_groups(self.db_path)
        self.assertTrue(result["ok"])
        token = result["grupos"][0]["token"]
        self.assertNotIn(group_id, str(result))
        self.assertTrue(save_groups(self.db_path, [token])["ok"])
        self.assertTrue(group_status(self.db_path)["grupos"][0]["selecionado"])

    @patch("kw_coupon_groups.BaileysWorker", FakeWorker)
    def test_capture_without_selected_groups_does_not_connect(self):
        result = capture_groups(self.db_path)
        self.assertFalse(result["ok"])
        self.assertEqual(FakeWorker.requests, [])

    def test_session_lease_rejects_a_second_owner(self):
        real_path = Path(self.temp.name) / "session.lease"
        with patch("notifiers.SESSION_LEASE_PATH", real_path):
            first = _SessionLease(0)
            second = _SessionLease(0)
            first.acquire()
            try:
                with self.assertRaises(TimeoutError):
                    second.acquire()
            finally:
                first.release()
            second.acquire()
            second.release()

    @patch("kw_coupon_groups.BaileysWorker", FakeWorker)
    def test_capture_ingests_only_messages_for_saved_groups(self):
        group_id = "987654321@g.us"
        FakeWorker.responses = [{"ok": True, "groups": [{"id": group_id, "name": "Cupons"}]}]
        token = refresh_groups(self.db_path)["grupos"][0]["token"]
        save_groups(self.db_path, [token])
        FakeWorker.responses = [{"ok": True, "messages": [
            {"group": group_id, "text": "Cupom REAL10 valido ate 31/12", "captured_at": 1},
            {"group": "other@g.us", "text": "IGNORAR", "captured_at": 2},
        ]}]
        ingested = []
        module = types.ModuleType("kw_coupons")
        module.ingest_message = lambda *args: ingested.append(args) or {
            "capturados": 1, "codigos": ["REAL10"]}
        with patch.dict(sys.modules, {"kw_coupons": module}):
            result = capture_groups(self.db_path)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mensagens_lidas"], 1)
        self.assertEqual(result["capturados"], 1)
        self.assertEqual(result["codigos"], ["REAL10"])
        self.assertEqual(ingested[0][1:], ("Cupom REAL10 valido ate 31/12", "Cupons", 1))


if __name__ == "__main__":
    unittest.main()
