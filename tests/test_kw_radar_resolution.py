import unittest
from datetime import datetime, timedelta, timezone
from dataclasses import replace
from models import Product
from kw_radar_resolution import resolve


class RadarResolutionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.p = Product('mercadolivre', 'MLB123', 'Monitor', 'https://www.mercadolivre.com.br/p/MLB123', 500, fetched_at=self.now)
        self.c = dict(market=self.p.source, received_url=self.p.url, observed_at=self.now.isoformat(), state='unverified')

    def check(self, expected, products=None, **changes):
        result = resolve(dict(self.c, **changes), [self.p] if products is None else products, self.now)
        self.assertEqual(result.state, expected)
        if expected != 'catalog_candidate':
            self.assertIsNone(result.product)
        return result

    def test_exact_catalog_match(self):
        self.assertIs(self.check('catalog_candidate').product, self.p)

    def test_short_link(self):
        self.check('requires_resolution', received_url='https://meli.la/example')

    def test_query_not_discarded(self):
        self.check('not_found', received_url=self.p.url+'?variant=2')

    def test_ambiguous(self):
        self.check('ambiguous', [self.p, replace(self.p, external_id='MLB456')])

    def test_stale_or_cached(self):
        self.check('requires_refresh', [replace(self.p, fetched_at=self.now-timedelta(hours=1))])
        self.check('requires_refresh', [replace(self.p, cached=True)])
        self.check('requires_refresh', [replace(self.p, refresh_failed=True)])

    def test_invalid_or_old_signal(self):
        self.check('invalid', state='approved')
        self.check('stale_signal', observed_at=(self.now-timedelta(hours=1)).isoformat())
        self.check('invalid', observed_at='bad')

    def test_no_cross_market_match(self):
        self.check('requires_resolution', market='shopee')
