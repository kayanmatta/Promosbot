import unittest
from urllib.parse import parse_qs, urlsplit
from affiliate import AffiliateLinkBuilder
from tests.test_models_formatter_affiliate import prod
from tests.test_discovery import collector, row

class AutopilotUpdateTests(unittest.TestCase):
    def test_ml_template_and_foreign_link_not_proof(self):
        p = prod(affiliate_url='https://meli.la/foreign')
        b = AffiliateLinkBuilder({'mercadolivre': 'https://meli.la/?u={url}'}, ml_matt_tool='123', strict_ml=True)
        self.assertFalse(b.build(p).tracked)
        self.assertEqual(b.build(p).url, p.url)

    def test_pagination_opt_in(self):
        c = collector([], ML_PAGINATION_ENABLED='true', COLLECT_PAGES='2')
        c._fetch.side_effect = [{'results':[row(1)]}, {'results':[row(2)]}]
        self.assertEqual([p.external_id for p in c.collect()], ['1','2'])
        self.assertEqual([parse_qs(urlsplit(x.args[0]).query)['offset'][0] for x in c._fetch.call_args_list], ['0','50'])

    def test_pagination_stops_repeated_page(self):
        c = collector([row(1)], ML_PAGINATION_ENABLED='true', COLLECT_PAGES='4')
        self.assertEqual(len(c.collect()), 1)
        self.assertEqual(c._fetch.call_count, 2)
