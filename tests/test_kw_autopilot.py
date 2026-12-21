import unittest
from unittest.mock import patch
from datetime import timedelta
from kw_autopilot import plan
from kw_radar_curation import Triage
from kw_link_registry import LinkRegistry, LinkEvidence
from revalidation import Review
from config import Settings
import tests.test_kw_price_evidence as fixtures


class AutopilotTests(unittest.TestCase):
    def setUp(self):
        fixtures.PriceEvidenceTests.setUp(self)
        self.settings = Settings()
        self.accounts = {self.p.source: 'own'}

    def run_plan(self):
        return plan(self.db, self.c, [self.p], self.settings, self.accounts, self.now)

    def register(self):
        LinkRegistry(self.db).put(LinkEvidence(self.p.source, self.p.external_id,
            self.p.url, 'https://meli.la/example', 'own', self.now,
            self.now + timedelta(hours=1), 'operator attestation'), self.p, 'own', self.now)

    def test_missing_history(self):
        self.assertEqual(self.run_plan().state, 'review')

    @patch('kw_autopilot.triage', return_value=Triage('shortlist', ()))
    def test_missing_link(self, _):
        self.assertEqual(self.run_plan().state, 'awaiting_link')

    @patch('kw_autopilot.triage', return_value=Triage('shortlist', ()))
    @patch('kw_autopilot.review', return_value=Review('valid', 'observation'))
    def test_never_auto_publish(self, review, _):
        self.register()
        before = self.db.conn.total_changes
        self.assertEqual(self.run_plan().state, 'awaiting_approval')
        self.assertEqual(self.db.conn.total_changes, before)
        self.accounts[self.p.source] = 'other'
        self.assertEqual(self.run_plan().state, 'awaiting_link')

    @patch('kw_autopilot.triage', return_value=Triage('shortlist', ()))
    @patch('kw_autopilot.review', return_value=Review('inconclusive', 'stock'))
    def test_revalidation_blocks(self, review, _):
        self.register()
        self.assertEqual(self.run_plan().reasons, ('stock',))
