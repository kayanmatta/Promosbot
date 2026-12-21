import unittest
import sqlite3
from datetime import datetime, timezone
from kw_ml_discovery import cycle

class Store:
    def __init__(self):
        self.conn=sqlite3.connect(':memory:')
        self.conn.execute('create table kv(key text primary key,value text)')
    def get_kv(self,k):
        row=self.conn.execute('select value from kv where key=?',(k,)).fetchone()
        return row[0] if row else None
    def set_kv(self,k,v):
        with self.conn: self.conn.execute('insert or replace into kv values (?,?)',(k,v))

class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.store=Store(); self.now=datetime.now(timezone.utc)
        self.post=dict(update_id=1,channel_post=dict(chat={'id':-123},message_id=5,date=int(self.now.timestamp()),text='https://meli.la/abc'))
    def tearDown(self): self.store.conn.close()
    def run_cycle(self,sources={'telegram:-123'},resolver=lambda u:'https://produto.mercadolivre.com.br/MLB-123'):
        return cycle(self.store,'test',sources,lambda t,o:[self.post],resolver,self.now)
    def test_ingest_and_replay(self):
        self.assertEqual(self.run_cycle()['candidates'],1)
        self.assertEqual(self.run_cycle()['candidates'],0)
    def test_unauthorized(self): self.assertEqual(self.run_cycle({'telegram:-999'})['candidates'],0)
    def test_retry(self):
        def fail(u): raise OSError()
        self.assertEqual(self.run_cycle(resolver=fail)['unresolved'],1)
        self.assertEqual(self.run_cycle()['candidates'],1)
    def test_no_sources(self):
        with self.assertRaises(ValueError): self.run_cycle(set())
