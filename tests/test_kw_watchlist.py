import sqlite3
import unittest
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from kw_watchlist import Watchlist, WatchTarget


class WatchTests(unittest.TestCase):
    def setUp(self):
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.execute('CREATE TABLE kv(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        self.watch = Watchlist(SimpleNamespace(conn=conn))
        self.now = datetime.now(timezone.utc)
        self.target = WatchTarget('t1','fones','shopee:1',10000,self.now+timedelta(days=1))

    def test_exact_match(self):
        self.watch.put(self.target,self.now)
        self.assertEqual(self.watch.matches('shopee:1','fones',10000,self.now),['t1'])
        self.assertEqual(self.watch.matches('shopee:2','fones',1,self.now),[])
        self.assertEqual(self.watch.matches('shopee:1','fones',10001,self.now),[])
        self.assertEqual(self.watch.matches('shopee:1','other',1,self.now),[])

    def test_expiry(self):
        self.watch.put(self.target,self.now)
        self.assertEqual(self.watch.matches('shopee:1','fones',1,self.target.expires_at),[])
        with self.assertRaises(ValueError): self.watch.put(self.target,self.target.expires_at)

    def test_update(self):
        self.watch.put(self.target,self.now)
        self.watch.put(replace(self.target,ceiling_cents=500),self.now)
        self.assertEqual(self.watch.matches('shopee:1','fones',501,self.now),[])

    def test_invalid_price(self):
        with self.assertRaises(ValueError): self.watch.put(replace(self.target,ceiling_cents=True),self.now)
        with self.assertRaises(ValueError): self.watch.matches('shopee:1','fones',0,self.now)
