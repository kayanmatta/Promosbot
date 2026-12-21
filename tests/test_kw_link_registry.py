import unittest
from datetime import datetime, timedelta, timezone
from dataclasses import replace
from kw_link_registry import LinkEvidence, LinkRegistry
from storage import SeenStore
from tests.test_models_formatter_affiliate import prod

class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(':memory:')
        self.addCleanup(self.store.close)
        self.registry = LinkRegistry(self.store)
        self.p = prod()
        self.now = datetime.now(timezone.utc)
        self.e = LinkEvidence(self.p.source, self.p.external_id, self.p.url,
                              'https://meli.la/test', 'kw', self.now,
                              self.now + timedelta(hours=1), 'operator attestation')

    def test_roundtrip_and_expiry(self):
        self.registry.put(self.e, self.p, 'kw', self.now)
        self.assertEqual(self.registry.lookup(self.p, 'kw', self.now), self.e)
        self.assertIsNone(self.registry.lookup(self.p, 'kw', self.e.expires_at))
        self.assertIsNone(self.registry.lookup(self.p, 'other', self.now))
        self.assertIsNone(self.registry.lookup(replace(self.p, url='https://mercadolivre.com.br/other'), 'kw', self.now))

    def test_invalid(self):
        for e in (replace(self.e, affiliate_url='https://evil.example/x'), replace(self.e, evidence=''), replace(self.e, external_id='other')):
            with self.assertRaises(ValueError):
                self.registry.put(e, self.p, 'kw', self.now)

    def test_corrupt(self):
        self.store.set_kv(self.registry.key(self.p.source,self.p.external_id,'kw'), '{}')
        self.assertIsNone(self.registry.lookup(self.p,'kw',self.now))
