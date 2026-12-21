import unittest

from config import Settings
from shopee_sources import Sources


import gzip
import io
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.error import HTTPError

from collection_budget import Budget, Policy
from shopee_cache import Cache
from tests.test_shopee_discovery import HEADER, row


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
        self.assertFalse(self.cycle(TimeoutError(), TimeoutError()))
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
class Consolidation(Fixture):
    def source(self):
        from shopee_multi import MultiFeed
        source = MultiFeed(self.cfg, "hibrido")
        self.addCleanup(source.close)
        return source

    def test_same_listing(self):
        source = self.source()
        self.http.side_effect = [response(self.item), response(self.item)]
        product, = source.collect()
        self.assertEqual(product.source, "shopee")
        self.assertEqual(len(product.enrichment["catalogs"]), 2)
        self.assertFalse(product.cached)
        repeat, = source.collect()
        self.assertTrue(repeat.cached)
        self.assertEqual(repeat.fetched_at, product.fetched_at)
        self.assertEqual(self.http.call_count, 2)

    def test_conflicts(self):
        source = self.source()
        self.http.side_effect = [response(self.item), response(self.item.replace("50,", "40,").replace("cozinha", "cozinha 220V"))]
        self.assertEqual(source.collect(), [])
        self.assertEqual(source.fields, {"title":1, "price":1})
        self.assertIn("1", source.rejections)

    def test_order(self):
        from dataclasses import replace
        self.cfg = replace(self.cfg, collection=replace(self.cfg.collection, products=1))
        other = row(2, "Organizador de cozinha")
        self.http.side_effect = [response(self.item), response(other), response(other), response(self.item)]
        self.assertEqual(self.source().collect()[0].external_id, self.source().collect()[0].external_id)

    def test_restart(self):
        from storage import SeenStore
        db = SeenStore(":memory:")
        self.addCleanup(db.close)
        self.http.side_effect = [response(self.item) for _ in range(4)]
        for expected in (False, True):
            source = self.source()
            source.checkpoint = db
            product, = source.collect()
            self.assertEqual(product.cached, expected)

    def test_partial(self):
        self.http.side_effect = [response(self.item), TimeoutError()]
        source = self.source()
        self.assertEqual(len(source.collect()), 1)
        self.assertTrue(source.partial)
class Diagnostic(Fixture):
    def run_cli(self):
        import json
        from main import main
        buffer = io.BytesIO()
        with patch("shopee_status.Settings.from_env", return_value=self.cfg), patch("sys.stdout") as out:
            out.buffer = buffer
            from shopee_status import run
            code = run()
        text = buffer.getvalue().decode("utf-8")
        for private in ("secret", "example.org", "token", "https://"):
            self.assertNotIn(private, text)
        return code, json.loads(text)

    def test_status(self):
        self.http.side_effect = [response(self.item), response(self.item.replace("50,", "35,"))]
        code, report = self.run_cli()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["conflicts_by_field"], {"price": 1})
        self.assertEqual(report["stats"]["duplicados"], 1)
        self.assertIn("admissão", report["selection"])

    def test_redaction(self):
        self.http.side_effect = [response(self.item), OSError("https://example.org/token")]
        code, report = self.run_cli()
        self.assertEqual(code, 1, report)
        self.assertEqual(report["sources"]["oficial.1"]["reason"], "connection")
        self.assertEqual(report["sources"]["br.1"]["selected"], 1)

    def test_no_other_mode(self):
        from main import main
        with patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
            main(["--shopee-sources", "--once"])
        self.http.assert_not_called()
class Safety(Fixture):
    def test_global_row_cap(self):
        from dataclasses import replace
        self.cache.cfg = replace(self.cfg, shopee_sources=replace(self.cfg.shopee_sources, total_rows=1))
        files = self.cycle(response(self.item))
        self.assertEqual(list(files), ["br.1"])
        self.assertEqual(self.cache.report["oficial.1"]["reason"], "global_limit")

    def test_old_modified(self):
        other = response(self.item, **{"Last-Modified":"Sun, 06 Nov 1994 08:49:37 GMT"})
        self.assertEqual(list(self.cycle(other, response(self.item))), ["oficial.1"])
        self.assertEqual(self.cache.report["br.1"]["state"], "stale")

    def test_modified_header_and_failure_preserve_snapshot(self):
        from email.utils import format_datetime
        header = format_datetime(self.now, usegmt=True)
        first = self.cycle(response(self.item, **{"Last-Modified":header}), response(self.item))
        self.cache.due.clear()
        reused = self.cycle(response(self.item.replace("50,", "bad,")), TimeoutError())
        self.assertEqual(first, reused)
        request = self.http.call_args_list[2].args[0]
        self.assertEqual(dict(request.header_items())["If-modified-since"], header)
        self.assertTrue(self.cache.report["br.1"]["cache"])

    def test_budget_exhaustion(self):
        self.http.side_effect = [response(self.item)]
        self.cache.cycle(Budget(Policy(requests=1)))
        self.assertEqual(self.http.call_count, 1)
        self.assertEqual(self.cache.report["oficial.1"]["reason"], "budget")

    def test_multipart_wiring_and_cache(self):
        from main import build_collectors
        cfg = Settings.from_env({"SHOPEE_FEEDS": """[{"id":"br","parts":[
            "https://example.org/a","https://example.org/b"]}]""", "COLLECT_INTERVAL":"0",
            "SHOPEE_FEED_URL":"https://example.org/c", "FINDS_MODE":"active"}, dotenv=None)
        from shopee_multi import MultiFeed
        for diagnostic in (True, False):
            self.assertFalse(any(s.source == "shopee" for s in build_collectors(cfg, diagnostic=diagnostic)))
        source = MultiFeed(cfg, "hibrido")  # somente diagnóstico explícito
        self.addCleanup(source.close)
        self.http.side_effect = [response(self.item), response(row(2, "Organizador de cozinha"))]
        self.assertEqual(len(source.collect()), 2)
        with patch("shopee_multi.rows", side_effect=AssertionError):
            self.assertTrue(all(p.cached for p in source.collect()))
        self.assertEqual(self.http.call_count, 2)

    def test_same_part_conflict(self):
        from shopee_multi import MultiFeed
        source = MultiFeed(self.cfg, "hibrido")
        self.addCleanup(source.close)
        self.http.side_effect = [response(self.item, self.item.replace("50,", "40,")), response(self.item)]
        self.assertEqual(source.collect(), [])
        self.assertEqual(source.fields["price"], 1)

    def test_no_legacy_when_disabled(self):
        from main import build_collectors
        cfg = Settings.from_env({"SHOPEE_FEEDS": """[{"id":"br","enabled":false,
            "url":"https://example.org/a"}]""", "SHOPEE_FEED_URL":"https://example.org/c"}, dotenv=None)
        self.assertFalse(any(s.source == "shopee" for s in build_collectors(cfg, diagnostic=True)))

    def test_expired_listing_does_not_gain_time(self):
        from shopee_multi import MultiFeed
        source = MultiFeed(self.cfg, "hibrido")
        self.addCleanup(source.close)
        self.http.side_effect = [response(self.item), response(row(2, "Artigo")),
                                 response(self.item, row(3, "Artigo")), response(row(2, "Artigo"))]
        self.assertEqual(len(source.collect()), 1)
        key, = source.previous
        signature, _ = source.previous[key]
        source.previous[key] = signature, (self.now - timedelta(days=4)).isoformat()
        source.cache.due.clear()
        self.assertEqual(source.collect(), [])
        self.assertEqual(source.last_stats["vencidos"], 1)

    def test_legacy_diagnostic(self):
        from main import main
        cfg = Settings.from_env({"SHOPEE_FEED_URL":"https://example.org/a"}, dotenv=None)
        self.http.return_value = response(self.item)
        with patch("shopee_status.Settings.from_env", return_value=cfg), patch("sys.stdout", io.StringIO()) as out:
            from shopee_status import run
            self.assertEqual(run(), 0)
            self.assertIn("legacy.1", out.getvalue())
