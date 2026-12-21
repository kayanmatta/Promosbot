import json
import unittest
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from collectors import MercadoLivreCollector, GenericJsonCollector
from config import Settings
from discovery import Planner, Watch
from main import build_collectors, collect_products
from tests.test_cycle import offer
from utils import HttpError


def row(i, **kw):
    return dict({"id": str(i), "title": "Notebook", "permalink": offer(i).url,
                 "price": 50, "original_price": 100}, **kw)


def collector(rows, **env):
    config = Settings.from_env(dict(SEARCH_QUERIES="notebook", COLLECT_INTERVAL="0",
                                    ML_PAUSE_SECONDS="0", ML_API_ENABLED="true", ML_ACCESS_TOKEN="test", **env), dotenv=None)
    c, = build_collectors(config, diagnostic=True)
    c._fetch = Mock(return_value={"results": rows})
    return c


class DiscoveryTests(unittest.TestCase):
    def test_ml_disabled_by_default(self):
        for env in ({"ML_ACCESS_TOKEN": "test"}, {"ML_API_ENABLED": "true"}):
            config = Settings.from_env(env, dotenv=None)
            for diagnostic in (True, False):
                self.assertFalse(any(isinstance(c, MercadoLivreCollector)
                                     for c in build_collectors(config, diagnostic=diagnostic)))

    def test_rotation_restart(self):
        def rounds():
            p = Planner("x", {"phones": ["c", "d"]})
            for _ in range(4):
                p.begin()
                yield p.queries(["a", "b"])[0].term
        self.assertEqual(list(rounds()), ["a", "c", "b", "d"])
        self.assertEqual(next(rounds()), "a")

    def test_request_rotation(self):
        c = collector([], COLLECT_REQUESTS="1", CATEGORY_QUERIES='{"phones":["fone"]}')
        for _ in range(2):
            collect_products([c])
        self.assertEqual([parse_qs(urlsplit(call.args[0]).query)["q"][0]
                          for call in c._fetch.call_args_list], ["notebook", "fone"])

    def test_product_shares(self):
        c = collector([], COLLECT_PRODUCTS="2", CATEGORY_QUERIES='{"phones":["fone"]}')
        c._fetch.side_effect = [{"results": [row(1), row(2)]}, {"results": [row(3)]}]
        self.assertEqual([p.external_id for p in c.collect()], ["1", "3"])

    def test_watch_priority_frequency_and_privacy(self):
        watches = [{"source": "mercadolivre", "id": "3", "priority": 1},
                   {"source": "mercadolivre", "id": "private", "priority": 2, "every": 2, "target": 55},
                   {"source": "mercadolivre", "id": "2", "priority": 90, "enabled": False}]
        c = collector([row(1), row(2), row(3), row("private")],
                      COLLECT_PRODUCTS="2", WATCHLIST=json.dumps(watches))
        for first in ("private", "3", "private"):
            stats = {}
            items, errors = collect_products([c], stats)
            self.assertFalse(errors)
            self.assertEqual([p.external_id for p in items], [first, "1"])
            info, = stats.values()
            self.assertEqual(info["categories"], {"computing": 2})
            self.assertEqual(info["strategies"].get("target", 0), int(first == "private"))
            self.assertNotIn("private", str(stats))
            self.assertEqual(info["requests"], 1)

    def test_no_stock_watch(self):
        c = collector([row(1, available_quantity=0)],
                      WATCHLIST='[{"source":"mercadolivre","id":"1"}]')
        self.assertEqual(c.collect(), [])
        self.assertTrue(c.rejections["1"].unavailable)

    def test_source_isolation(self):
        c = collector([])
        c._fetch.side_effect = HttpError(403)
        other = GenericJsonCollector("shop", "local", [], fetch=lambda _: [row(1, url="https://shop.test/p")])
        products, errors = collect_products([c, other])
        self.assertEqual((len(products), len(errors)), (1, 1))

    def test_shared_budget(self):
        c = collector([row(1)], COLLECT_REQUESTS="1")
        other = collector([row(2)], COLLECT_REQUESTS="1")
        items, _ = collect_products([c, other])
        self.assertEqual(len(items), 1)
        other._fetch.assert_not_called()
        self.assertTrue(other.partial)

    def test_bad_settings(self):
        for watch in ({"enabled": 1}, {"every": 0}, {"priority": -1}, {"target": -10}):
            value = dict(source="amazon", id="id", **watch)
            s = Settings.from_env({"WATCHLIST": json.dumps([value])}, dotenv=None)
            self.assertIn("WATCHLIST", str(s.validate(dry_run=True)))
        self.assertIn("CATEGORY_QUERIES", str(Settings(category_queries='{"xxx":true}').validate(True)))

    def test_popularity_requires_explicit_adapter(self):
        p = Planner("kabum")
        p.begin()
        self.assertEqual(p.queries(["hardware"], popular=True)[0].strategy, "popular")
        self.assertEqual(p.queries(["hardware"])[0].strategy, "keyword")
