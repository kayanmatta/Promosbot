import csv
import io
import json
from dataclasses import replace
from datetime import timedelta
from email.utils import format_datetime

from shopee_cache import modified
from shopee_merge import Comparison
from shopee_multi import MultiFeed
from shopee_status import inspect_sources
from tests.test_shopee_discovery import HEADER, row
from tests.test_shopee_multi import Fixture, response


def body(**extra):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([*HEADER.split(","), *extra])
    writer.writerow([*row(1, "Organizador de cozinha").split(","), *extra.values()])
    return response(raw=buf.getvalue().encode())


class Reconciliation(Fixture):
    def run_pair(self, a, b, limit=500):
        cfg = replace(self.cfg, collection=replace(self.cfg.collection, products=limit))
        source = MultiFeed(cfg, "hibrido")
        self.addCleanup(source.close)
        self.http.side_effect = [a, b]
        return inspect_sources(source)

    def test_catalog_shapes(self):
        a = body(global_item_attributes='[{"attr_id":1,"status":2}]')
        b = body(condition="new", model_ids="123", model_names="small", shop_name="private",
                 shop_rating="4.9", cb_option="x", like="2", global_category3="home", global_catid3="1")
        result = self.run_pair(a, b)
        self.assertEqual(result["stats"]["conflitos"], 0)
        self.assertEqual(result["stats"]["aceitos"], 1)
        self.assertEqual(result["stats"]["divergencias_informativas"], 1)
        self.assertEqual(len(result["differences_by_reason"]["missing_column"]), 10)
        self.assertNotIn("private", json.dumps(result))
        self.assertFalse(result["admission_evaluated"])

    def test_empty_and_unknown_header(self):
        r = self.run_pair(body(condition="", private_secret="x"), body(condition="new"))
        self.assertFalse(r["conflicts_by_field"])
        self.assertNotIn("private_secret", json.dumps(r))
        self.assertEqual(r["differences_by_reason"]["empty_value"], {"condition": 1})
        self.assertEqual(r["differences_by_reason"]["missing_column"], {"outros": 1})

    def test_attribute_order(self):
        r = self.run_pair(body(global_item_attributes='[{"a":1,"b":2},{"c":3}]', condition="NEW"),
                          body(global_item_attributes='[{"c":3}, {"b":2,"a":1}]', condition="new"))
        self.assertEqual(r["stats"]["aceitos"], 1)
        self.assertEqual(r["differences_by_reason"]["representation"], {"condition":1, "global_item_attributes":1})

    def test_prices(self):
        r = self.run_pair(response(self.item), response(self.item.replace(",50,", ",50.00,")))
        self.assertEqual(r["stats"]["aceitos"], 1)
        self.assertEqual(r["differences_by_reason"]["representation"]["price"], 1)

    def test_metadata(self):
        r = self.run_pair(body(like="7", shop_rating="3"), body(like="9", shop_rating="5"))
        self.assertEqual(r["differences_by_reason"]["metadata"], {"like":1, "shop_rating":1})
        self.assertEqual(r["stats"]["aceitos"], 1)

    def test_block_differences(self):
        for field, first, second in (
            ("capacity", "512GB", "1TB"), ("condition", "new", "used"),
            ("model_ids", "123", "456"), ("brand", "abc", "def"),
            ("availability", "available", "unavailable"), ("stock", "3", "0"),
            ("global_item_attributes", '[{"a":1}]', '[{"a":2}]'),
            ("global_item_attributes", '{"capacity":["1","2"]}', '{"capacity":["2","1"]}'),
        ):
            with self.subTest(field=field):
                r = self.run_pair(body(**{field:first}), body(**{field:second}))
                self.assertEqual(r["stats"]["conflitos"], 1)
                self.assertEqual(r["stats"]["aceitos"], 0)
                self.assertEqual(r["conflicts_by_field"][field], 1)

    def test_third_source_cannot_hide_contradiction(self):
        c = Comparison()
        for record in ({}, {"condition":"new"}, {"condition":"used"}):
            c.add(1, record)
        c.finish()
        self.assertIn(1, c.blocked)

    def test_complementary_conflict(self):
        r = self.run_pair(body(capacity="512GB"), body(capacidade="1TB"))
        self.assertEqual(r["conflicts_by_field"]["capacity"], 1)

    def test_disputed_sale(self):
        r = self.run_pair(response(self.item), response(row(1, "Organizador de cozinha", sale="25")))
        self.assertEqual(r["conflicts_by_field"]["sale_price"], 1)
        self.assertEqual(r["stats"]["aceitos"], 0)

    def test_limited(self):
        c = Comparison()
        c.remaining = 1
        c.add(1, {"condition":"new"})
        self.assertTrue(c.limited)
        self.assertIn(1, c.blocked)

    def test_cap_is_not_failure(self):
        r = self.run_pair(response(self.item), response(row(2, "Organizador de cozinha")), limit=1)
        self.assertEqual(r["status"], "complete")
        self.assertTrue(r["candidate_limit_reached"])
        self.assertEqual(r["stats"]["fora_do_corte"], 1)
        self.assertIsNone(r["error"])

    def test_unavailable(self):
        self.assertEqual(self.run_pair(TimeoutError(), TimeoutError())["status"], "failed")
        self.assertEqual(self.run_pair(response(self.item), TimeoutError())["status"], "partial")

    def test_modified_header(self):
        tomorrow = self.now + timedelta(days=1)
        for h in ("invalid", "Sun, 06 Nov 1994 08:49:37", format_datetime(tomorrow)):
            self.assertIsNone(modified(h, self.now))
        first = self.now - timedelta(hours=3)
        header = {"Last-Modified":format_datetime(first, usegmt=True)}
        snapshot = self.cycle(response(self.item, **header), response(self.item))
        stamp = snapshot["br.1"].stamp
        self.assertEqual(stamp, first.replace(microsecond=0))
        self.cache.due.clear()
        newer = {"Last-Modified":format_datetime(self.now, usegmt=True)}
        again = self.cycle(response(self.item, **newer), response(self.item))
        self.assertEqual(again["br.1"].stamp, stamp)
        self.assertTrue(self.cache.report["br.1"]["cache"])
