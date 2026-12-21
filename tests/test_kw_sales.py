import unittest
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
import sqlite3
from kw_sales import Commission, SalesLedger

class SalesTests(unittest.TestCase):
    def setUp(self):
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.execute('CREATE TABLE kv(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        self.ledger = SalesLedger(SimpleNamespace(conn=conn))
        self.now = datetime.now(timezone.utc)
        self.row = Commission('shopee','kw','order-1','fones','pending',1200,self.now-timedelta(days=1),'report-1')

    def put(self,*rows):
        self.ledger.import_report(rows,'shopee','kw',self.now)

    def test_reconcile_without_double_count(self):
        self.put(self.row)
        self.put(self.row)
        self.put(replace(self.row,status='paid',observed_at=self.now))
        self.assertEqual(self.ledger.totals('shopee','kw')['fones'],dict(pending=0,approved=0,paid=1200,cancelled=0))

    def test_cancelled_replaces_paid(self):
        self.put(replace(self.row,status='paid'))
        self.put(replace(self.row,status='cancelled',observed_at=self.now))
        self.assertEqual(self.ledger.totals('shopee','kw')['fones']['paid'],0)

    def test_atomic_scope(self):
        with self.assertRaises(ValueError):
            self.put(self.row,replace(self.row,account='other'))
        self.assertEqual(self.ledger.totals('shopee','kw'),{})

    def test_stale_and_conflict(self):
        self.put(replace(self.row,observed_at=self.now))
        for row in (self.row,replace(self.row,observed_at=self.now,cents=5)):
            with self.assertRaises(ValueError): self.put(row)

    def test_invalid_amount_and_future(self):
        for row in (replace(self.row,cents=-1),replace(self.row,cents=1.5),replace(self.row,observed_at=self.now+timedelta(days=1))):
            with self.assertRaises(ValueError): self.put(row)
