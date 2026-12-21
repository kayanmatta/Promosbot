from dataclasses import replace
from config import Settings
from kw_radar_curation import triage
import tests.test_kw_price_evidence as fixtures
import unittest


class RadarCurationTests(unittest.TestCase):
    def setUp(self):
        fixtures.PriceEvidenceTests.setUp(self)
        self.settings = Settings()

    def check(self, p):
        return triage(self.db, self.c, [p], self.settings, self.now)

    def test_old_console(self):
        for title in ('Console PS4', 'PlayStation 3 Slim', 'PS Vita'):
            if title == 'PS Vita':
                title = 'PlayStation Vita'
            self.assertEqual(self.check(replace(self.p, title=title)).state, 'rejected')

    def test_unknown_stock_and_history(self):
        result = self.check(self.p)
        self.assertEqual(result.state, 'review')
        self.assertIn('availability_unconfirmed', result.reasons)
        self.assertIn('history_missing', result.reasons)

    def test_reported_coupon(self):
        result = self.check(replace(self.p, coupon='TEST'))
        self.assertIn('coupon_reported', result.reasons)
        self.assertEqual(result.state, 'review')

    def test_no_match(self):
        self.assertEqual(triage(self.db, self.c, [], self.settings, self.now).reasons, ('not_found',))
