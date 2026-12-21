import unittest
from unittest.mock import Mock, patch

from tools import shopee_api_study as s


class StudyTests(unittest.TestCase):
    def test_order(self):
        p = [[dict(itemId=i+1, sales=n) for i, n in enumerate(page)]
             for page in ([4, 3, 4], [5, None, 6])]
        self.assertEqual(s.ordering(p), [[3, 3], [1, 2], [1, 1], 3])

    def test_overlap(self):
        a, b = dict(itemId=1), dict(itemId=2)
        stats = s.coverage({"a": [a, a, b], "b": [b]}, {"1"}, {})
        self.assertEqual(stats["total"], [2, 1, ["2"]])
        self.assertEqual(stats["pares"]["a/b"], 1)
        self.assertEqual(stats["a"], [3, 2, 1, 0, 1])

    def test_delta(self):
        events = [dict(updateType=t, columns='{"itemid":2}') for t in ("NEW", "DELETE", "UPDATE")]
        self.assertEqual(s.delta_sample(events)[1:], [1, 1])
        self.assertEqual(s.delta_sample([])[1:], [0, 0])

    def test_catalog_order(self):
        c = Mock()
        f = dict(datafeedName="BR", datafeedId="private", referenceId="abc", totalCount=100)
        c.call.side_effect = [{"listItemFeeds": {"feeds": [f]}},
                              {"listItemFeeds": {"feeds": [dict(f, datafeedId="second")]}}] + [{}]*5
        out = {}
        s.catalogs(c, out)
        self.assertEqual(out["DELTA0"]["iguais"], [True, False, True, False])
        self.assertEqual(len(out["DELTA0"]["offsets"]), 5)
        self.assertNotIn("private", str(out))

    def test_enrichment(self):
        row = dict(itemId=2, sales=0, priceMin=3, priceMax=4, productName="Teste")
        n, counts = s.enrich([row, row], {"2": [dict(title="Teste", sale_price="3.5")]})
        self.assertEqual((n, counts["sales"], counts["csv_na_faixa"], counts["condition"]), (1, 1, 1, 0))

    def test_hint_only(self):
        rows = [dict(itemId=1, productName="Capa para EAF40"), dict(itemId=2, productName="EAF400")]
        self.assertEqual(s.model_stats(rows, s.MODELS[2], {}), [2, 1, 0, 0, 0, ["1"]])

    def test_campaign_no_keyword(self):
        c = Mock()
        c.call.return_value = {}
        out = {}
        s.campaigns(c, out)
        self.assertEqual(c.call.call_count, 2)
        self.assertEqual(out["termos"]["cupom"], [0, None])

    @patch.object(s, "read_local", return_value=(set(), {}, {}))
    def test_empty(self, local):
        c = Mock()
        c.call.return_value = {}
        out = {}
        s.discovery(c, out)
        self.assertEqual(out["rotas"]["total"], [0, 0, []])

    @patch.object(s, "read_local", return_value=(set(), {}, {}))
    def test_followup(self, local):
        c = Mock()
        c.call.return_value = {}
        c.transport.return_value = (200, {"errors": [{"message": "internal private"}]}, None)
        out = {}
        s.followup(c, out)
        c.transport()
        self.assertEqual(out["erros"], [[None, ["internal"]]])
        self.assertNotIn("private", str(out))
        self.assertLessEqual(c.call.call_count, 18)
