import unittest
from dataclasses import asdict, replace
from kw_link_batch import prepare, match
from tests.test_models_formatter_affiliate import prod

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.p = prod()
        self.q = replace(self.p, external_id='other', url='https://mercadolivre.com.br/other')
        self.requests = prepare([self.p, self.q, self.p], 'kw')
        self.responses = [dict(asdict(r), affiliate_url=f'https://meli.la/test{i}') for i,r in enumerate(self.requests)]

    def test_order_independent(self):
        self.assertEqual(len(self.requests), 2)
        result, pending = match(self.requests, reversed(self.responses))
        self.assertEqual(result[self.requests[0].request_id], self.responses[0]['affiliate_url'])
        self.assertFalse(pending)

    def test_partial(self):
        _, pending = match(self.requests, self.responses[:1])
        self.assertEqual(pending, self.requests[1:])

    def test_mismatch(self):
        for field, value in [('account','other'), ('external_id','bad'), ('affiliate_url','https://evil.example/x'), ('request_id','bad')]:
            with self.assertRaises(ValueError):
                match(self.requests, [dict(self.responses[0], **{field:value})])

    def test_duplicates(self):
        with self.assertRaises(ValueError):
            match(self.requests, [self.responses[0]]*2)
        with self.assertRaises(ValueError):
            match(self.requests, [self.responses[0], dict(self.responses[1], affiliate_url=self.responses[0]['affiliate_url'])])

    def test_conflict_and_limit(self):
        with self.assertRaises(ValueError):
            prepare([self.p, replace(self.p, url=self.q.url)], 'kw')
        with self.assertRaises(ValueError):
            prepare([self.p, self.q], 'kw', limit=1)
