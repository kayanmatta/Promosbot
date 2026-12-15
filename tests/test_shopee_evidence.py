import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

from tests import helpers  # noqa: F401
from collection_budget import Policy
from config import Settings
from main import main
from shopee_evidence import enrich
from storage import _deserialize_product, _serialize_product
from tests.test_shopee_and_ranking import collector, feed


class EvidenceTests(unittest.TestCase):
    def test_alias_and_backlog(self):
        product = collector(feed()).collect()[0]
        self.assertEqual(product.source_category_id, "2")
        self.assertEqual(product.enrichment["explicit"]["subcategory_id"]["value"], "1")
        self.assertEqual(product.enrichment["description"], "desc")
        data = _serialize_product(product)
        self.assertEqual(_deserialize_product(data).enrichment, product.enrichment)
        old = json.loads(data)
        old.pop("enrichment")
        self.assertEqual(_deserialize_product(json.dumps(old)).enrichment, {})

    def test_structured_optional(self):
        data = enrich({"global_category2": "Discos", "rating_count": "10", "sold_count": "150",
                       "global_item_attributes": json.dumps({"Marca": "Exemplo", "Modelo": "A",
                                                             "capacity": "480 GB", "interface": "SATA"}),
                       "title": "SSD 480GB"})
        self.assertEqual(data["normalized"]["capacity"], "480gb")
        self.assertEqual(data["explicit"]["brand"]["origin"], "global_item_attributes.Marca")
        self.assertEqual(data["explicit"]["sold_count"]["value"], 150)
        self.assertEqual(data["explicit"]["rating_count"]["value"], 10)
        self.assertEqual(data["explicit"]["subcategory"]["value"], "Discos")
        self.assertFalse(data["ambiguous"])

    def test_no_guesses(self):
        for raw in ("{", "texto", '{"brand":"A","brand":"B"}', '[{"id": 123}]', '{"brand":{"value":"X"}}', "x"*17000):
            data = enrich({"title": "Kingston SSD 480 GB", "global_item_attributes": raw,
                           "sold_count": "2k+", "rating_count": "-1"})
            self.assertFalse(data["explicit"])
            self.assertEqual(data["inferred"]["capacity"], {"480gb": "title"})

    def test_ambiguities(self):
        for title, field in (("SSD 120 GB a 480 GB", "capacity"), ("127/220V", "voltage"),
                             ("2 ou 4 unidades", "pack"), ("120-480gb", "capacity")):
            data = enrich({"title": title})
            self.assertIn(field, data["ambiguous"])
            self.assertIn("price_variant", data["ambiguous"])

    def test_contradictions(self):
        data = enrich({"global_category1_id": "1", "global_catid1": "2",
                       "description": "versão 220 V", "voltage": "127 V",
                       "global_item_attributes": '[{"name":"color","value":["A","B"]}]'})
        self.assertEqual(set(data["conflicts"]), {"category_id", "voltage", "color"})
        self.assertFalse(data["explicit"])


class DiagnosticTests(unittest.TestCase):
    def execute(self, raw):
        cfg = Settings(shopee_feed_url="https://feed.invalid/SECRET", collection=Policy(products=2))
        with patch.object(Settings, "from_env", return_value=cfg) as settings, \
                patch("collectors._request", return_value=raw), patch("main.SeenStore") as store, \
                patch("main.build_channels") as channels, redirect_stdout(io.StringIO()) as out:
            code = main(["--shopee-diagnose"])
        settings.assert_called_once_with(read_only=True)
        store.assert_not_called()
        channels.assert_not_called()
        self.assertNotIn("SECRET", out.getvalue())
        return code, out.getvalue()

    def test_sanitized_sample(self):
        code, report = self.execute(b'title,price,global_item_attributes,SECRET\nSECRET,10,{},x\n'
                                    b',inf,{,y\nSECRET,5,,z\n')
        self.assertEqual(code, 0)
        for term in ("amostra limitada sim", "50.0%", "price • preenchimento 100.0% • válidos 1",
                     "objeto", "json_invalido", "campo_4"):
            self.assertIn(term, report)

    def test_bad_csv(self):
        for raw in (b"title,title\nSECRET,SECRET", b'title,price\n"SECRET', b"SECRET"):
            self.assertEqual(self.execute(raw)[0], 1)

    def test_exclusive(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["--shopee-diagnose", "--telegram-test"])

    def test_family_report(self):
        code, report = self.execute(b"title,price\nFone SECRET,10\nFone XYZ,20\n")
        self.assertEqual(code, 0)
        self.assertIn("'earphones': 2", report)
