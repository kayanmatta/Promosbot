import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from kw_ml_bridge import (affiliate_check, make_batch, original_identity, read_json,
                          save_response, status, validate_response, write_json)
from kw_link_registry import LinkRegistry
from models import Product
from storage import SeenStore

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
ACCOUNT = "example"
TOOL = "12345"
URL1 = "https://produto.mercadolivre.com.br/MLB-12345-fone-_JM"
URL2 = "https://produto.mercadolivre.com.br/MLB-23456-mouse-_JM"
CATALOG = "https://www.mercadolivre.com.br/fone/p/MLB456"
# Synthetic examples only; never navigate to them.
def link(n=1):
    return f"https://www.mercadolivre.com.br/social/{ACCOUNT}?matt_word={ACCOUNT}&matt_tool={TOOL}&forceInApp=true&ref=FAKEexampleRef{n}%3D%3D"

def response(batch, indexes=None):
    fields = ("request_id", "source", "external_id", "original_url", "account")
    rows = batch["requests"]
    return dict(version=1, batch_id=batch["batch_id"], responses=[
        dict({k: rows[i][k] for k in fields}, affiliate_url=link(i+1), confirmed=True)
        for i in (range(len(rows)) if indexes is None else indexes)])

def product():
    return Product("mercadolivre", "MLB12345", "Fone Bluetooth", URL1, 100,
                   seller="Loja exemplo", identity={"variant":"Preto"}, fetched_at=NOW)

class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")
        self.addCleanup(self.store.close)

    def test_original_and_catalog(self):
        self.assertEqual(original_identity(URL1), ("MLB12345", "listing"))
        self.assertEqual(original_identity(CATALOG), ("MLB456", "catalog"))
        for url in ["https://meli.la/foo", URL1+"?matt_word=other", URL1+"#other",
                    URL1+"?session=private", URL1.replace("produto.", "evil."),
                    URL1.replace("mercadolivre.com.br", "mercadolivre.com.br.evil.com"),
                    "https://www.mercadolivre.com.br/afiliados/hub"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                original_identity(url)

    def test_affiliate_exact_account(self):
        self.assertEqual(affiliate_check(link(), ACCOUNT, TOOL), link())
        for url in [link().replace("matt_word=example", "matt_word=other"),
                    link().replace("matt_tool=12345", "matt_tool=999"),
                    link()+"&matt_word=example", link()+"&token=secret", URL1,
                    "https://meli.la/foo", link().replace("/social/example", "/social/other"),
                    link().replace("mercadolivre.com.br", "mercadolivre.com.br.evil.com")]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                affiliate_check(url, ACCOUNT, TOOL)

    def test_manual_partial_and_replay(self):
        batch = make_batch(ACCOUNT, TOOL, NOW, urls=[URL1, "", URL2, URL1, CATALOG])
        self.assertEqual(len(batch["requests"]), 3)
        result = save_response(self.store, batch, response(batch, [2, 0]), NOW)
        self.assertEqual(result, dict(received=2, registered=0, awaiting_catalog=2, unmatched=1, publication=False))
        self.assertEqual(status(self.store, NOW)["states"], {"awaiting_catalog":2})
        self.assertTrue(save_response(self.store, batch, response(batch, [2, 0]), NOW)["replay"])
        with self.assertRaises(ValueError):
            save_response(self.store, batch, response(batch), NOW)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM delivery_queue").fetchone()[0], 0)
        self.assertEqual(status(self.store, NOW+timedelta(days=8))["states"], {"expired":2})

    def test_fresh_catalog_registry(self):
        p = product()
        self.store.save_backlog([p], NOW)
        batch = make_batch(ACCOUNT, TOOL, NOW, products=self.store.load_backlog())
        self.assertEqual(len(batch["requests"]), 1)
        result = save_response(self.store, batch, response(batch), NOW)
        self.assertEqual(result["registered"], 1)
        self.assertEqual(LinkRegistry(self.store).lookup(p, ACCOUNT, NOW).affiliate_url, link())
        self.assertEqual(make_batch(ACCOUNT, TOOL, NOW, products=[p], registry=LinkRegistry(self.store))["requests"], [])
        self.assertIsNone(LinkRegistry(self.store).lookup(p, ACCOUNT, NOW+timedelta(days=7)))

    def test_changed_snapshot_does_not_register(self):
        p = product()
        batch = make_batch(ACCOUNT, TOOL, NOW, products=[p])
        p.identity["variant"] = "Branco"
        self.store.save_backlog([p], NOW)
        result = save_response(self.store, batch, response(batch), NOW)
        self.assertEqual(result["awaiting_catalog"], 1)
        self.assertIsNone(LinkRegistry(self.store).lookup(p, ACCOUNT, NOW))

    def test_manual_does_not_promote_even_with_product(self):
        p = product()
        self.store.save_backlog([p], NOW)
        batch = make_batch(ACCOUNT, TOOL, NOW, urls=[URL1])
        self.assertEqual(save_response(self.store, batch, response(batch), NOW)["registered"], 0)

    def test_stale_and_ambiguous_products(self):
        p = product()
        self.assertEqual(make_batch(ACCOUNT, TOOL, NOW, products=[p,p])["requests"], [])
        p.fetched_at -= timedelta(hours=1)
        self.assertEqual(make_batch(ACCOUNT, TOOL, NOW, products=[p])["requests"], [])

    def test_duplicate_across_batches_atomic(self):
        batch1 = make_batch(ACCOUNT, TOOL, NOW, urls=[URL1])
        save_response(self.store, batch1, response(batch1), NOW)
        batch2 = make_batch(ACCOUNT, TOOL, NOW, urls=[URL2,CATALOG])
        with self.assertRaises(ValueError):
            save_response(self.store, batch2, response(batch2), NOW)
        self.assertEqual(status(self.store, NOW)["states"], {"awaiting_catalog":1})
        self.assertIsNone(self.store.get_kv("kw:ml-bridge:batch:"+batch2["batch_id"]))

    def test_tampered_or_unconfirmed_response(self):
        batch = make_batch(ACCOUNT, TOOL, NOW, urls=[URL1, URL2])
        for field, val in [("request_id", "x"), ("confirmed", 1), ("original_url", URL2),
                           ("account", "other"), ("affiliate_url", URL1)]:
            data = response(batch)
            data["responses"][0][field] = val
            with self.subTest(field=field), self.assertRaises(ValueError):
                save_response(self.store, batch, data, NOW)
        self.assertEqual(status(self.store, NOW)["states"], {})

    def test_expiry_conflicting_urls_and_duplicate(self):
        batch = make_batch(ACCOUNT, TOOL, NOW, urls=[URL1, URL2])
        with self.assertRaises(ValueError):
            validate_response(batch, response(batch), NOW+timedelta(days=2))
        data = response(batch)
        data["responses"][1]["affiliate_url"] = data["responses"][0]["affiliate_url"]
        with self.assertRaises(ValueError):
            validate_response(batch, data, NOW)
        with self.assertRaises(ValueError):
            make_batch(ACCOUNT, TOOL, NOW, urls=[URL1, URL1+"?quantity=2"])

    def test_json_io(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"batch.json"
            batch = make_batch(ACCOUNT, TOOL, NOW, urls=[URL1])
            write_json(path, batch)
            self.assertEqual(read_json(path), batch)
            with self.assertRaises(FileExistsError):
                write_json(path, batch)
            path.write_text('{"a":1,"a":2}')
            with self.assertRaises(ValueError):
                read_json(path)
            path.write_bytes(b"x"*(256*1024+1))
            with self.assertRaises(ValueError):
                read_json(path)

if __name__ == "__main__":
    unittest.main()
