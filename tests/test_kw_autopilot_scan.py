import unittest
from unittest.mock import patch
from kw_autopilot_scan import scan
from kw_autopilot import Plan
from kw_radar_intake import RadarIntake
import tests.test_kw_price_evidence as fixtures


class ScanTests(unittest.TestCase):
    def setUp(self):
        fixtures.PriceEvidenceTests.setUp(self)
        for i in range(3):
            RadarIntake(self.db, ['a']).ingest('a', str(i), self.p.url, self.now, self.now)

    def run_scan(self, sources=('a',)):
        return scan(self.db, sources, [self.p], None, {}, self.now, limit=1)

    @patch('kw_autopilot_scan.plan', return_value=Plan('review'))
    def test_resume_and_restart(self, planner):
        for expected in (False, False, True, False):
            results, done = self.run_scan()
            self.assertEqual(len(results), 1)
            self.assertEqual(done, expected)
        self.assertEqual(planner.call_count, 4)

    @patch('kw_autopilot_scan.plan', side_effect=RuntimeError('failure'))
    def test_failure_does_not_checkpoint(self, planner):
        before = self.db.conn.total_changes
        with self.assertRaises(RuntimeError):
            self.run_scan()
        self.assertEqual(self.db.conn.total_changes, before)

    @patch('kw_autopilot_scan.plan', return_value=Plan('review'))
    def test_revoked_source(self, planner):
        results, _ = self.run_scan(())
        self.assertEqual(results, [])
        planner.assert_not_called()
