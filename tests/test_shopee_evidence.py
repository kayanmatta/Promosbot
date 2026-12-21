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
    def execute(self, raw, *args):
        cfg = Settings(shopee_feed_url="https://feed.invalid/SECRET", collection=Policy(products=2))
        with patch.object(Settings, "from_env", return_value=cfg) as settings, \
                patch("collectors._request", return_value=raw), patch("main.SeenStore") as store, \
                patch("main.build_channels") as channels, redirect_stdout(io.StringIO()) as out:
            from shopee_diagnostic import run
            options = dict(zip(args[::2], map(int,args[1::2])))
            code = run(options.get("--sample-size"),options.get("--examples",0))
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

    def test_nested_paths_and_opt_in(self):
        obj = [{"attribute_name": "Marca", "attribute_value_list": [
            {"value_id": 123456789, "display_value": "SECRET"}, {"SECRET": "abc"}]}]
        raw = self.csv([["Produto especial", json.dumps(obj)], ["Outro", json.dumps(obj)]],
                       ["title", "global_item_attributes"])
        code, report = self.execute(raw, "--examples", "1")
        self.assertEqual(code, 0)
        self.assertIn("$[].attribute_value_list[].display_value (texto)': 2", report)
        self.assertIn("'brand': 2", report)
        self.assertIn("sem interpretação 2", report)
        self.assertIn("Atributos estruturados reconhecidos {}", report)
        self.assertNotIn("123456789", report)
        self.assertEqual(report.count("Exemplo estrutural"), 1)
        self.assertNotIn("Exemplo estrutural", self.execute(raw)[1])

    @staticmethod
    def csv(rows, fields):
        import csv
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(fields)
        writer.writerows(rows)
        return output.getvalue().encode()

    def test_description(self):
        text = "<p>Produto&nbsp;útil\n\t 220 V</p><script>SECRET 127 V</script>"
        data = enrich({"description": text})
        self.assertEqual(data["description"], "Produto útil 220 V")
        self.assertNotIn("voltage", data["ambiguous"])
        raw = self.csv([[text], ["x"*2049], ["<style>SECRET</style>"], [""]], ["description"])
        code, report = self.execute(raw, "--sample-size", "4")
        self.assertEqual(code, 0)
        for term in ("válidos 2", "'truncada': 1", "'rejeitada_sem_texto': 1", "'vazia': 1",
                     "'quebra de linha': 1", "'tabulação': 1", "'total': 1"):
            self.assertIn(term, report)

    def test_categories_and_sanitized_titles(self):
        raw = self.csv([["Produto especial", "Casa", 17, "Cortina", 21],
                        ["https://example.invalid/SECRET", "Casa", 17, "Cortina", 21],
                        ["cliente@example.invalid", "Casa", 17, "Cortina", 21]],
                       ["title", "global_category1", "global_catid1", "global_category2", "global_catid2"])
        _, report = self.execute(raw, "--sample-size", "3", "--examples", "5")
        for term in ("17 Casa", "21 Cortina", "'unknown': 3", "'curtain': 3",
                     "sem evidência específica", "Produto especial"):
            self.assertIn(term, report)
        self.assertNotIn("example", report)
        self.assertNotIn("Produto especial", self.execute(raw)[1])

    def test_sample_spread_and_states(self):
        raw = b"title,item_rating,global_item_attributes\nA,1,{}\nMouse,,[\nB,2,{}\nC,3,{}\nSSD,9,[]\nD,4,{}\n"
        _, report = self.execute(raw, "--sample-size", "2")
        self.assertIn("'mouse': 1", report)
        self.assertIn("'ssd': 1", report)
        self.assertIn("vazios 1 • inválidos 1", report)
        self.assertIn("inválidos 1 • sem interpretação 1", report)
        self.assertIn("sold_count", report)

    def test_limited_vocabulary(self):
        obj = [{"attr_id": 999888, "attr_val_id": 123456, "attr_val": "Preto", "status": 2},
               {"attr_val": "SECRET"}]
        raw = self.csv([[json.dumps(obj)]], ["global_item_attributes"])
        _, report = self.execute(raw, "--examples", "1")
        self.assertIn("$[].attr_val preto", report)
        self.assertNotIn("999888", report)
        self.assertNotIn("123456", report)
        self.assertNotIn("preto", self.execute(raw)[1])
        self.assertFalse(enrich({"global_item_attributes": json.dumps(obj)})["explicit"])

    def test_sample_ceiling(self):
        _, report = self.execute(b"title\n" + b"Fone\n"*10001, "--sample-size", "10000")
        self.assertIn("'earphones': 10000", report)
        self.assertIn("10000 entre 10001", report)

    def test_invalid_options(self):
        for args in (["--sample-size", "10"], ["--shopee-diagnose", "--sample-size", "10001"],
                     ["--shopee-diagnose", "--examples", "6"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)
