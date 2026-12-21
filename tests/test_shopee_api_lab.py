import unittest
from unittest.mock import Mock, patch

from tools import shopee_api_lab as lab

ENV = {"SHOPEE_API_APP_ID": "123456", "SHOPEE_API_SECRET": "demo", "SHOPEE_API_MAX_RETRIES": "2"}


class LabTests(unittest.TestCase):
    def setUp(self):
        sleep = patch.object(lab.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_vector(self):
        raw = lab.payload("{\nbrandOffer{\n    nodes{\n        commissionRate\n        offerName\n    }\n}\n}")
        self.assertTrue(lab.signature("123456", 1577836800, raw, "demo") ==
                        "dc88d72feea70c80c52c3399751a7d34966763f51a7f056aa070a5e9df645412")

    def test_signed_body(self):
        def post(body, headers, timeout):
            self.assertTrue(body == lab.payload("ação"))
            self.assertTrue(headers["Authorization"].endswith(lab.signature("123456", 17, body, "demo")))
            return 200, {"data": {}}, None
        with patch.object(lab.time, "time", return_value=17):
            lab.Client(ENV, transport=post).call("a", "ação")

    def test_stop(self):
        for status, errors in [(401, []), (403, []), (429, []), (200, ["rate limit"]), (200, ["signature"])]:
            c = lab.Client(ENV, transport=Mock(return_value=(status, {"errors": errors}, None)))
            with self.assertRaises(lab.Stop):
                c.call("a", "{}")
            self.assertEqual(c.count, 1)

    def test_no_leak(self):
        c = lab.Client(ENV, transport=Mock(return_value=(200, {"errors": ["invalid parameter demo"]}, None)))
        self.assertEqual(c.call("a", "{}"), {})
        self.assertEqual(c.events, {"a": "graphql"})
        self.assertEqual(c.count, 1)

    def test_budget(self):
        c = lab.Client(ENV, 2, Mock(return_value=(503, {}, None)))
        with self.assertRaises(lab.Stop):
            c.call("a", "{}")
        self.assertEqual(c.count, 2)
        self.assertEqual(lab.Client(ENV, 1000).limit, 100)

    def test_page(self):
        for more in (True, False):
            c = Mock()
            c.call.return_value = {"op": {"nodes": [{}], "pageInfo": {"hasNextPage": more}}}
            self.assertEqual(len(lab.page(c, {}, "a", "op", "id", "x:1", pages=10)), 1 + more)

    def test_links(self):
        self.assertFalse(lab.short("https://shope.ee.example.org/foo"))
        self.assertTrue(lab.short("https://s.shopee.com.br/abc"))
        self.assertFalse(lab.original("https://shopee.com.br/product/1/3?token=x", "3"))

    def test_endpoint(self):
        with self.assertRaises(lab.Stop):
            lab.Client(dict(ENV, SHOPEE_API_URL="https://example.org"))

    def test_report(self):
        c = lab.Client(ENV, transport=Mock(return_value=(200, {"data": {"conversionReport": {"nodes": []}}}, None)))
        out = {}
        lab.reports(c, out)
        self.assertEqual(out["relatorio"][0], 0)
        with self.assertRaises(lab.Stop):
            lab.reports(c, out)

    def test_no_retry_mutation(self):
        c = lab.Client(ENV, transport=Mock(return_value=(503, {}, None)))
        lab.shorten(c, {}, ["https://shopee.com.br/product/1/3"])
        self.assertEqual(c.count, 1)

    def test_retry_then_success(self):
        post = Mock(side_effect=[TimeoutError(), (200, {"data": {"ok": True}}, None)])
        c = lab.Client(ENV, transport=post)
        self.assertEqual(c.call("a", "{}"), {"ok": True})
        self.assertEqual(c.count, 2)

    def test_redirect_not_followed(self):
        c = lab.Client(ENV, transport=Mock(return_value=(307, {}, None)))
        self.assertEqual(c.call("a", "{}"), {})
        self.assertEqual(c.count, 1)

    def test_feeds(self):
        c = Mock()
        c.call.side_effect = [
            {"listItemFeeds": {"feeds": [{"datafeedId": "private", "referenceId": "private"}]}},
            {"getItemFeedData": {"rows": [{"columns": '{"price":"hidden","token":"private"}',
                                           "updateType": "UPDATE"}]}},
            {"listItemFeeds": {"feeds": []}},
        ]
        out = {}
        lab.feeds(c, out)
        self.assertEqual(out["FULL0"], [{"price": 1}, {"UPDATE": 1}])
        self.assertNotIn("private", str(out))
        self.assertNotIn("hidden", str(out))

    def test_orders_aggregate_only(self):
        c = Mock()
        c.call.return_value = {"conversionReport": {"nodes": [
            {"conversionId": "private", "orders": [{"items": [{"modelId": "private"}]}]}]}}
        out = {}
        lab.reports(c, out)
        self.assertNotIn("private", str(out))
        self.assertEqual(out["relatorio"][3]["modelId"], [1, 1])
