import unittest
from unittest.mock import Mock
from admin.kw_discovery import run, summarize
from tools.shopee_api_lab import Stop


class DiscoveryCLITests(unittest.TestCase):
    def test_reuses_discovery_api(self):
        d = Mock(interval=30, status={"state": "done", "created": 10, "raw": "secret"})
        emit = Mock()
        self.assertEqual(run(d, once=True, stop_type=Stop, emit=emit), 0)
        d.run.assert_called_once_with(d.plan.return_value, automatic=True)
        self.assertNotIn("secret", emit.call_args.args[0])
        self.assertIn('"publication": false', emit.call_args.args[0])

    def test_error_or_partial_not_success(self):
        for state in ("error", "partial"):
            d = Mock(interval=30, status={"state": state})
            self.assertEqual(run(d, once=True, stop_type=Stop, emit=Mock()), 1)
        d = Mock(interval=30)
        d.plan.side_effect = Stop("orcamento")
        self.assertEqual(run(d, once=True, stop_type=Stop, emit=Mock()), 1)
        d.run.assert_not_called()

    def test_watch_backs_off_and_stops_auth_failure(self):
        d = Mock(interval=30)
        d.plan.side_effect = [Stop("limite_remoto"), Stop("http_401")]
        sleep = Mock()
        self.assertEqual(run(d, once=False, stop_type=Stop, emit=Mock(), sleep=sleep), 1)
        sleep.assert_called_once_with(60)
        d.run.assert_not_called()

    def test_do_not_copy_external_raw_fields(self):
        self.assertEqual(summarize(dict(state="weird secret", reason="private", created=-1,
                                        updated=True, token="private")), {"state": "error", "publication": False})


if __name__ == "__main__":
    unittest.main()
