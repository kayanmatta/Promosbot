import unittest
from dataclasses import replace
from kw_radar_resolution import resolve
from kw_plan_results import read_results
from hashlib import sha256
import json
import tests.test_kw_price_evidence as fixtures

class AuditTests(unittest.TestCase):
    def setUp(self):
        fixtures.PriceEvidenceTests.setUp(self)

    def test_fragment_preserved(self):
        candidate = dict(self.c, received_url=self.p.url + '#variant=2')
        self.assertEqual(resolve(candidate, [self.p], self.now).state, 'not_found')

    def test_infinite_price_rejected(self):
        self.assertEqual(resolve(self.c, [replace(self.p, price=float('inf'))], self.now).state, 'requires_refresh')

    def test_corrupt_results_ignored(self):
        prefix = 'kw:plan:' + sha256(json.dumps(['a']).encode()).hexdigest() + ':'
        for i, raw in enumerate(['{', '[]', '{"state":"review","publication":true}', '{"state":"review","publication":false}']):
            self.db.set_kv(prefix + str(i), raw)
        self.assertEqual(read_results(self.db.conn, ['a']), [{'state':'review','publication':False}])
