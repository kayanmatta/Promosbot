import unittest
from unittest.mock import Mock, patch

from collection_budget import Policy
from collectors import CollectorError, KabumCollector, MercadoLivreCollector
from config import Settings
from tests.test_kabum import item
from utils import HttpError


def kabum(responses, **limits):
    collector = KabumCollector(["x"], fetch=Mock(side_effect=responses), pause=0)
    collector.policy = Policy(interval=0, **limits)
    return collector


class Pagination(unittest.TestCase):
    def test_empty_stops(self):
        c = kabum([{"data": []}])
        self.assertEqual(c.collect(), [])
        self.assertEqual(c._fetch.call_count, 1)

    def test_repeat_stops_with_latest_price(self):
        c = kabum([{"data": [item()]}, {"data": [item(offer={"price": 99})]}], pages=4)
        self.assertEqual([p.price for p in c.collect()], [99])
        self.assertEqual(c._fetch.call_count, 2)

    def test_partial_page(self):
        for problem in (OSError(), {"data": None}, HttpError(429, retry_after=100)):
            c = kabum([{"data": [item()]}, problem])
            self.assertEqual(len(c.collect()), 1)
            self.assertTrue(c.partial)

    def test_product_limit(self):
        c = kabum([{"data": [item(), dict(item(), id=2)]}], products=1)
        self.assertEqual(len(c.collect()), 1)
        self.assertEqual(c._fetch.call_count, 1)

    def test_deadline(self):
        now = [0]
        c = kabum([{"data": [item()]}], seconds=2)
        c.timer = lambda: now[0]
        c.pause = 3
        self.assertEqual(len(c.collect()), 1)
        self.assertTrue(c.partial)
        self.assertEqual(c._fetch.call_count, 1)

    def test_retry_counts_inside_transport(self):
        c = MercadoLivreCollector(["a"], pause=0)
        c.policy = Policy(requests=1, interval=0)
        with patch("utils._download", side_effect=HttpError(500)) as call:
            with self.assertRaises(CollectorError):
                c.collect()
        self.assertEqual(call.call_count, 1)

    def test_rate_limit_persists_in_process(self):
        c = kabum([HttpError(429, retry_after=120)])
        c.timer = lambda: 0
        for _ in range(2):
            with self.assertRaises(CollectorError):
                c.collect()
        self.assertEqual(c._fetch.call_count, 1)

    def test_ml_dedupes_queries_and_stops(self):
        rows = [{"results": [dict(id="a", price=n, title="x", permalink="https://ml/1")]} for n in (10, 20)]
        c = MercadoLivreCollector(["a", "b", "c"], fetch=Mock(side_effect=rows), pause=0)
        c.policy = Policy(requests=2, interval=0)
        self.assertEqual([p.price for p in c.collect()], [20])
        self.assertTrue(c.partial)

    def test_settings(self):
        for name in ("PAGES", "PRODUCTS", "REQUESTS", "INTERVAL", "SECONDS"):
            key = "COLLECT_" + name
            for bad in ("-1", "abc", "nan", "100000"):
                config = Settings.from_env({key: bad}, dotenv=None)
                self.assertIn(key, str(config.validate(dry_run=True)))
