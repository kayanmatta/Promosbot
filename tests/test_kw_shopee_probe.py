import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from config import Settings
from kw_shopee_probe import run, show
from tools import shopee_api_lab as lab

ENV = {"SHOPEE_API_ENABLED": "true", "SHOPEE_API_APP_ID": "123456",
       "SHOPEE_API_SECRET": "private-key-sample", "SHOPEE_API_MAX_RETRIES": "2"}


def product(key=42, **fields):
    return dict({"itemId": key, "shopId": 7, "shopName": "Loja",
                 "productName": "Panela para cozinha inox 20cm",
                 "productLink": f"https://shopee.com.br/product/7/{key}",
                 "priceMin": "100", "priceMax": "150",
                 "imageUrl": "https://down-br.img.susercontent.com/file/abc",
                 "ratingStar": "4.9", "offerLink": "https://s.shopee.com.br/PRIVATE", "sales": 5000},
                **fields)


def response(*rows):
    return 200, {"data": {"productOfferV2": {"nodes": list(rows),
                                            "pageInfo": {"hasNextPage": True}}}}, None


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(shopee_api_enabled=True)
        p = patch.object(lab.time, "sleep")
        p.start()
        self.addCleanup(p.stop)

    def sample(self, transport, env=ENV):
        return run(self.settings, environ=env, transport=transport)

    def test_config_flag_and_no_network_when_disabled(self):
        self.assertTrue(Settings.from_env(ENV, dotenv=None).shopee_api_enabled)
        self.assertFalse(Settings.from_env({}, dotenv=None).shopee_api_enabled)
        transport = Mock()
        self.settings.shopee_api_enabled = False
        self.assertEqual(self.sample(transport)["state"], "desativada")
        transport.assert_not_called()

    def test_missing_keys_and_wrong_endpoint_never_call(self):
        transport = Mock()
        for env in ({"SHOPEE_API_ENABLED": "true"}, dict(ENV, SHOPEE_API_URL="https://evil.invalid")):
            self.assertEqual(self.sample(transport, env)["state"], "configuracao_invalida")
        transport.assert_not_called()

    def test_deduplicates_and_no_publishable_or_links(self):
        transport = Mock(side_effect=[response(product()), response(product(), product(43))])
        report = self.sample(transport)
        self.assertEqual(report["requests"], 2)
        self.assertEqual(report["unique"], 2)
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["valid"], 2)
        self.assertFalse(report["publication"])
        self.assertTrue(report["sample"])
        for row in report["sample"]:
            self.assertEqual(row["decision"], "revisao")
            self.assertFalse(row["publication"])
            self.assertEqual((row["minimum"], row["maximum"]), (100, 150))
        out = io.StringIO()
        with redirect_stdout(out):
            show(report)
        self.assertNotIn("https://", str(report) + out.getvalue())
        self.assertNotIn("private-key-sample", str(report) + out.getvalue())
        for call in transport.call_args_list:
            body = json.loads(call.args[0])["query"]
            self.assertIn("page:1,limit:20", body)
            self.assertNotIn("mutation", body)

    def test_conflicts_discard_and_obsolete_blocked(self):
        transport = Mock(side_effect=[response(product(), product(43, productName="Console PlayStation 4")),
                                      response(product(priceMin="99"))])
        report = self.sample(transport)
        self.assertEqual(report["conflicts"], 1)
        self.assertEqual(report["decisions"], {"rejeitados": 1})
        self.assertFalse(report["sample"])

    def test_partial_failure_retains_first_route(self):
        transport = Mock(side_effect=[response(product()), (429, {}, None)])
        report = self.sample(transport)
        self.assertEqual(report["state"], "partial")
        self.assertEqual(report["valid"], 1)
        self.assertEqual(report["routes"]["populares"], "http_429")

    def test_auth_rate_and_no_retry(self):
        for status, data in ((401, {}), (403, {}), (429, {}), (200, {"errors": ["signature invalid"]})):
            with self.subTest(status=status):
                transport = Mock(return_value=(status, data, None))
                self.assertEqual(self.sample(transport)["state"], "error")
                transport.assert_called_once()

    def test_malformed_response_and_budget(self):
        transport = Mock(return_value=(200, {"data": {"productOfferV2": {"nodes": "bad"}}}, None))
        report = self.sample(transport, dict(ENV, SHOPEE_API_HOURLY_BUDGET="1"))
        self.assertEqual(report["state"], "error")
        self.assertEqual(report["routes"]["recomendados"], "resposta_invalida")
        transport.assert_called_once()

    def test_single_invalid_row_does_not_drop_valid(self):
        transport = Mock(side_effect=[response(None, product(priceMin="not money"), product(43)), response()])
        report = self.sample(transport)
        self.assertEqual(report["valid"], 1)
        self.assertEqual(report["invalid"], 2)

    def test_collect_only_keeps_diagnostics_out_of_main_pipeline(self):
        from main import main
        with patch("main.Settings.from_env", return_value=self.settings), \
             patch("main.setup_logging"), patch("main.signal.signal"), \
             patch("main.build_collectors", return_value=[]), \
             patch("kw_shopee_probe.run", return_value={"state":"ok", "requests":1, "sample":[], "publication":False}) as probe, \
             patch("main.run_cycle", side_effect=AssertionError("publication")), \
             patch("main.SeenStore", side_effect=AssertionError("database")), \
             patch("main.build_channels", side_effect=AssertionError("channels")), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--once", "--collect-only"]), 0)
            probe.assert_called_once()
            probe.reset_mock()
            self.assertEqual(main(["--demo", "--collect-only"]), 0)
            probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
