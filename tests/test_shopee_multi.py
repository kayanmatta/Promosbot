import unittest

from config import Settings
from shopee_sources import Sources


class Configuration(unittest.TestCase):
    def test_legacy(self):
        s = Settings.from_env({"SHOPEE_FEED_URL": "https://example.org/a"}, dotenv=None)
        self.assertTrue(s.shopee_enabled)
        self.assertFalse(s.shopee_sources.configured)

    def test_parts(self):
        s = Settings.from_env({"SHOPEE_FEEDS": """[
          {"id":"br","url":"https://example.org/a"},
          {"id":"off","url":"https://example.org/b","enabled":false},
          {"id":"oficial","parts":["https://example.org/c","https://example.org/d?secret"],"priority":1,"refresh_minutes":60}
        ]"""}, dotenv=None)
        self.assertEqual([p.key for p in s.shopee_sources.parts], ["oficial.1", "oficial.2", "br.1"])
        self.assertNotIn("secret", repr(s.shopee_sources))
        self.assertIn("https://example.org/d?secret", s.secrets())

    def test_invalid(self):
        for raw in ('{}', '[{"id":"br","url":"http://example.org/secret"}]',
                    '[{"id":"br","url":"https://user:secret@example.org/a"}]',
                    '[{"id":"br","parts":[]}]', 'secret'):
            with self.assertRaisesRegex(ValueError, "SHOPEE_FEEDS") as e:
                Sources.parse({"SHOPEE_FEEDS": raw})
            self.assertNotIn("secret", str(e.exception))
        with self.assertRaises(ValueError):
            Sources.parse({"SHOPEE_MULTI_TOTAL_ROWS":"500001"})
import gzip
import io
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.error import HTTPError

from collection_budget import Budget, Policy
from shopee_cache import Cache
from tests.test_shopee_discovery import HEADER, row


def response(*items, raw=None, **headers):
    obj = io.BytesIO(raw if raw is not None else ("\n".join([HEADER, *items]) + "\n").encode())
    obj.headers = headers
    obj.status = 200
    return obj


class Fixture(unittest.TestCase):
    def setUp(self):
        self.cfg = Settings.from_env({"SHOPEE_FEEDS": """[
            {"id":"br","url":"https://example.org/a?secret","refresh_minutes":5},
            {"id":"oficial","url":"https://example.org/b"}]""", "COLLECT_INTERVAL":"0"}, dotenv=None)
        self.cache = Cache(self.cfg)
        self.addCleanup(self.cache.close)
        p = patch("shopee_cache.open_request")
        self.http = p.start()
        self.addCleanup(p.stop)
        self.item = row(1, "Organizador de cozinha")
        self.now = datetime.now(timezone.utc)

    def cycle(self, *responses):
        self.http.side_effect = responses
        return self.cache.cycle(Budget(Policy(interval=0)), clock=lambda: self.now)


class Downloads(Fixture):
    def test_conditional(self):
        result = self.cycle(response(self.item, ETag='"private"'), response(self.item))
        self.cache.due["br.1"] = 0
        self.now += timedelta(hours=1)
        again = self.cycle(HTTPError("", 304, "", {}, None))
        self.assertEqual(result, again)
        self.assertEqual(self.http.call_count, 3)
        self.assertEqual(dict(self.http.call_args.args[0].header_items())["If-none-match"], '"private"')
        self.assertNotIn("private", str(self.cache.report))
        self.now += timedelta(days=3)
        self.assertFalse(self.cycle())
        self.assertEqual(self.cache.report["br.1"]["state"], "stale")

    def test_partial(self):
        self.assertEqual(list(self.cycle(HTTPError("", 403, "secret", {}, None), response(self.item))), ["oficial.1"])
        self.assertEqual(self.cache.report["br.1"]["state"], "expired")
        self.assertNotIn("secret", str(self.cache.report))

    def test_gzip_and_repeated(self):
        raw = response(self.item).getvalue()
        first = self.cycle(response(raw=gzip.compress(raw)), response(self.item))
        self.cache.due.clear()
        again = self.cycle(response(raw=raw), response(raw=b"broken"))
        self.assertEqual(first, again)
        self.assertEqual(self.cache.report["br.1"]["state"], "unchanged")
        self.assertEqual(self.cache.report["oficial.1"]["state"], "unavailable")

    def test_limits(self):
        from dataclasses import replace
        cache = Cache(replace(self.cfg, shopee_sources=replace(self.cfg.shopee_sources, file_mib=1)))
        self.addCleanup(cache.close)
        self.http.side_effect = [response(raw=gzip.compress(b"x" * 1100000)),
                                 response(self.item, **{"Content-Length": "1100000"})]
        self.assertFalse(cache.cycle(Budget(Policy(interval=0))))
        self.assertEqual([p["reason"] for p in cache.report.values()], ["size", "size"])
