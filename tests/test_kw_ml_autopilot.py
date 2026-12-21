import sqlite3
import unittest
from types import SimpleNamespace as NS
from kw_ml_autopilot import run_round

class Store:
    def __init__(self):
        self.conn=sqlite3.connect(':memory:')
        self.conn.execute('create table kv(key text primary key,value text)')
    def load_backlog(self): return []
    def set_kv(self,k,v):
        with self.conn: self.conn.execute('insert or replace into kv values (?,?)',(k,v))

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.store=Store(); self.calls=[]
        self.settings=NS(ml_matt_word='ours',ml_matt_tool='123')
    def tearDown(self): self.store.conn.close()
    def run_pilot(self,sender=None,market='mercadolivre'):
        return run_round(self.store,self.settings,'token',{'telegram:-1'},discover=lambda *a:{'candidates':1},planner=lambda *a: ([(dict(market=market,received_url='https://produto.mercadolivre.com.br/MLB-123'),NS(state='review'))],True),sender=sender)
    def send(self,text):
        self.calls.append(text); return NS(ok=True,message_id='abc',dry_run=False,uncertain=False)
    def test_preview(self): self.assertFalse(self.run_pilot()['publication'])
    def test_send_once(self):
        self.assertEqual(self.run_pilot(self.send)['pilot'],'confirmed')
        self.run_pilot(self.send); self.assertEqual(len(self.calls),1)
        self.assertNotIn('https://',self.calls[0])
    def test_other_market(self):
        self.run_pilot(self.send,'shopee'); self.assertFalse(self.calls)
    def test_uncertain_no_replay(self):
        def fail(text): raise TimeoutError()
        with self.assertRaises(TimeoutError): self.run_pilot(fail)
        self.run_pilot(self.send); self.assertFalse(self.calls)
