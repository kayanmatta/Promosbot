"""Headless CLI integration with the actual private catalog and mocked API."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from .catalog import Catalog
from .discovery import Discovery, lab
from .kw_discovery import run

ENV = {"SHOPEE_API_ENABLED": "true", "SHOPEE_API_APP_ID": "123456",
       "SHOPEE_API_SECRET": "mock-secret", "SHOPEE_API_HOURLY_BUDGET": "1"}


class HeadlessIntegrationTests(unittest.TestCase):
    def test_persists_private_catalog_and_reuses_hourly_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            catalog = Catalog(root / "catalog")
            product = dict(itemId=42, shopId=7, shopName="Loja",
                           productName="Panela inox 20cm",
                           productLink="https://shopee.com.br/product/7/42",
                           priceMin="100", priceMax="100",
                           imageUrl="https://cf.shopee.com.br/file/test-image",
                           ratingStar="4.9", offerLink="https://s.shopee.com.br/ABC",
                           sales=500, commission="4.5")
            transport = Mock(return_value=(200, {"data":{"productOfferV2":{
                "nodes":[product], "pageInfo":{"hasNextPage":False}}}}, None))
            discovery = Discovery(catalog, ENV, transport, root)
            emit = Mock()
            self.assertEqual(run(discovery, once=True, stop_type=lab.Stop, emit=emit), 0)
            report = json.loads(emit.call_args.args[0])
            self.assertEqual(report["created"], 1)
            self.assertFalse(report["publication"])
            card = catalog.detail("shopee", "42")
            self.assertFalse(card["publicavel"])
            self.assertFalse(card["preco_vinculado"])
            self.assertNotEqual(card["condicao"], "novo_declarado")
            with catalog.db() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM requests WHERE kind='shopee'").fetchone()[0], 1)
                self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='delivery_queue'").fetchone())
            another = Discovery(Catalog(root / "catalog"), ENV, transport, root)
            self.assertEqual(run(another, once=True, stop_type=lab.Stop, emit=emit), 1)
            self.assertEqual(json.loads(emit.call_args.args[0])["reason"], "orcamento")
            transport.assert_called_once()


if __name__ == "__main__":
    unittest.main()
