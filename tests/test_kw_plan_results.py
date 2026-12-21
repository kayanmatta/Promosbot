import unittest
from unittest.mock import patch
from kw_autopilot import Plan
from kw_autopilot_scan import scan
from kw_plan_results import read_results
from kw_radar_intake import RadarIntake
import tests.test_kw_price_evidence as fixtures


class ResultTests(unittest.TestCase):
    def setUp(self):
        fixtures.PriceEvidenceTests.setUp(self)
        RadarIntake(self.db, ['a']).ingest('a', '1', self.p.url, self.now, self.now)

    @patch('kw_autopilot_scan.plan', return_value=Plan('review', ('missing',)))
    def test_snapshot_and_scope(self, planner):
        scan(self.db, ['a'], [self.p], None, {}, self.now)
        rows = read_results(self.db.conn, ['a'])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['state'], 'review')
        self.assertFalse(rows[0]['publication'])
        self.assertEqual(read_results(self.db.conn, []), [])
        planner.return_value = Plan('awaiting_link')
        scan(self.db, ['a'], [self.p], None, {}, self.now)
        self.assertEqual([r['state'] for r in read_results(self.db.conn, ['a'])], ['awaiting_link'])

    @patch('kw_autopilot_scan.plan', return_value=Plan('review'))
    def test_atomic_checkpoint(self, planner):
        self.db.conn.execute("CREATE TRIGGER fail_scan BEFORE INSERT ON kv WHEN NEW.key LIKE 'kw:scan:%' BEGIN SELECT RAISE(ABORT, 'failure'); END")
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            scan(self.db, ['a'], [self.p], None, {}, self.now)
        self.assertEqual(read_results(self.db.conn, ['a']), [])
