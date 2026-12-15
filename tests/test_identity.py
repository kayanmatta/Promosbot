import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from identity import gtin, normalized
from storage import SeenStore, SCHEMA_VERSION
from tests.test_cycle import NOW, offer


def item(source="a", **attrs):
    p = offer(1)
    p.source = source
    p.identity = attrs
    return p


class IdentityTests(unittest.TestCase):
    def test_gtin(self):
        for value in ("96385074", "036000291452", "4006381333931", "04006381333931"):
            self.assertEqual(gtin(value), value.zfill(14))
        for value in ("00000000", "123", "4006381333932", "9638-5074", 96385074):
            self.assertIsNone(gtin(value))

    def test_units(self):
        p = item(brand="  ExÉmplo ", capacity="500 GB", voltage="127 V")
        self.assertEqual(normalized(p), dict(category="other", brand="exemplo", capacity="500gb", voltage="127v"))

    def test_original_and_queue(self):
        p = item(color="Pérola")
        with SeenStore(":memory:") as db:
            self.assertEqual(db.resolve_listing(p), db.resolve_listing(p))
            raw, = db.conn.execute("SELECT original FROM listings").fetchone()
            self.assertEqual(json.loads(raw)["attributes"], p.identity)
            db.save_backlog([p])
            self.assertEqual(db.load_backlog()[0].identity, p.identity)

    def test_separate_incomplete_and_variants(self):
        with SeenStore(":memory:") as db:
            ids = {db.resolve_listing(p).canonical_id for p in
                   (item(), item("b"), item(size="p"), item(size="g"))}
            self.assertEqual(len(ids), 4)

    def test_v5_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "sample.db")
            with SeenStore(path) as db:
                db.set_kv("fixture", "ok")
                db.mark_sent(offer(1), "test", NOW)
                db.save_backlog([offer(1)])
                db.conn.execute("DROP TABLE observations")
                db.conn.execute("DROP TABLE match_keys")
                db.conn.execute("DROP TABLE listings")
                db.conn.execute("DROP TABLE canonical_products")
                db.conn.execute("INSERT INTO price_history VALUES ('x',1,'old')")
                db.conn.execute("PRAGMA user_version=5")
                db.conn.commit()
            with patch("storage.identity.schema", side_effect=RuntimeError), self.assertRaises(RuntimeError):
                SeenStore(path)
            conn = sqlite3.connect(path)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 5)
            conn.close()
            with SeenStore(path) as db:
                self.assertEqual(db.conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
                self.assertEqual(db.get_kv("fixture"), "ok")
                self.assertEqual(len(db.load_backlog()), 1)
                self.assertFalse(db.needs_delivery(offer(1), "test", now=NOW))
                self.assertEqual(db.conn.execute("SELECT price FROM price_history").fetchone()[0], 1)
