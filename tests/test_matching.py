import json
import unittest

from storage import SeenStore
from tests.test_identity import item


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.db = SeenStore(":memory:")
        self.addCleanup(self.db.close)

    def resolve(self, p):
        return self.db.resolve_listing(p).canonical_id

    def test_valid_code(self):
        a, b = item(gtin="4006381333931"), item("b", ean="04006381333931")
        b.title = "Texto diferente"
        self.assertEqual(self.resolve(a), self.resolve(b))
        self.assertNotEqual(a.dedupe_key, b.dedupe_key)
        self.resolve(b)
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM listings").fetchone()[0], 2)

    def test_mpn(self):
        self.assertEqual(self.resolve(item(brand="ABC", mpn="XY-3")),
                         self.resolve(item("b", brand="abc", mpn="xy-3")))

    def test_model(self):
        attrs = dict(brand="a", model="xy", capacity="256 GB", ram="4GB", color="azul",
                     condition="novo", pack=1, kind="telefone")
        a, b = item(**attrs), item("b", **attrs)
        a.category_key = b.category_key = "phones"
        self.assertEqual(self.resolve(a), self.resolve(b))
        b.identity.pop("ram")
        self.assertNotEqual(self.resolve(a), self.resolve(b))

    def test_conflicts(self):
        for key, left, right in (("voltage", "127V", "220V"), ("capacity", "500 GB", "1 TB"),
                                 ("capacity", "128GB", "256GB"), ("pack", 1, 2), ("size", "P", "M"),
                                 ("condition", "novo", "recondicionado"), ("model", "x", "x pro"),
                                 ("kind", "celular", "acessorio"), ("color", "red", "blue")):
            a = item(gtin="4006381333931", **{key: left})
            b = item("b", gtin="4006381333931", **{key: right})
            self.assertNotEqual(self.resolve(a), self.resolve(b))
            decision = self.db.conn.execute("SELECT decision FROM listings ORDER BY id DESC").fetchone()[0]
            self.assertIn(key, json.loads(decision)["fields"])

    def test_title_veto(self):
        a = item(gtin="4006381333931")
        for title in ("modelo Pro", "Plus", "Max", "kit", "Capa compatível", "128 GB", "220V"):
            b = item("b", gtin="4006381333931")
            b.title = title
            self.assertNotEqual(self.resolve(a), self.resolve(b))

    def test_ambiguous(self):
        a = item(brand="a", mpn="11")
        self.resolve(a)
        conn = self.db.conn
        conn.execute("INSERT INTO canonical_products SELECT 'dup', profile FROM canonical_products")
        conn.execute("INSERT INTO match_keys SELECT token, 'dup' FROM match_keys")
        self.resolve(item("b", **a.identity))
        self.assertIn("ambiguidade", conn.execute("SELECT decision FROM listings WHERE source='b'").fetchone()[0])

    def test_invalid_gtin(self):
        attrs = dict(gtin="123", brand="a", mpn="x")
        self.assertNotEqual(self.resolve(item(**attrs)), self.resolve(item("b", **attrs)))
