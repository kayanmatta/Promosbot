import unittest
from datetime import datetime, timedelta, timezone
from dataclasses import replace, asdict
from kw_link_batch import prepare
from kw_link_import import import_batch
from kw_link_registry import LinkRegistry
from storage import SeenStore
from tests.test_models_formatter_affiliate import prod

class ImportTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(':memory:')
        self.addCleanup(self.store.close)
        self.registry = LinkRegistry(self.store)
        self.products = [prod(), replace(prod(), external_id='second', url='https://mercadolivre.com.br/second')]
        self.requests = prepare(self.products, 'kw')
        self.responses = [dict(asdict(r), affiliate_url='https://meli.la/link'+str(i), evidence='operator attestation') for i,r in enumerate(self.requests)]
        self.now = datetime.now(timezone.utc)
        self.end = self.now + timedelta(hours=1)

    def run_import(self, responses, account='kw', products=None):
        return import_batch(self.registry, self.requests, responses, self.products if products is None else products, account, self.now, self.end)

    def test_reverse_order(self):
        self.assertEqual(self.run_import(reversed(self.responses)), (2, ()))
        for p,r in zip(self.products,self.responses):
            self.assertEqual(self.registry.lookup(p,'kw',self.now).affiliate_url,r['affiliate_url'])

    def test_partial(self):
        self.assertEqual(self.run_import(self.responses[:1]), (1,self.requests[1:]))
        self.assertIsNone(self.registry.lookup(self.products[1],'kw',self.now))

    def test_invalid_second_no_partial_write(self):
        self.responses[1]['evidence'] = ''
        with self.assertRaises(ValueError): self.run_import(self.responses)
        self.assertIsNone(self.registry.lookup(self.products[0],'kw',self.now))

    def test_account_mismatch(self):
        with self.assertRaises(ValueError): self.run_import(self.responses,'other')

    def test_changed_product(self):
        with self.assertRaises(ValueError): self.run_import(self.responses,products=self.products[:1])
        self.assertIsNone(self.registry.lookup(self.products[0],'kw',self.now))
