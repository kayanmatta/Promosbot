import unittest
from datetime import datetime, timedelta, timezone
from dataclasses import replace
from models import Product
from storage import SeenStore
from kw_price_evidence import evaluate


class PriceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.db = SeenStore(':memory:')
        self.addCleanup(self.db.close)
        self.p = Product('mercadolivre', 'MLB123', 'Monitor', 'https://www.mercadolivre.com.br/p/MLB123', 80, fetched_at=self.now)
        self.c = dict(market=self.p.source, received_url=self.p.url, observed_at=self.now.isoformat(), state='unverified')

    def seed(self):
        for day in range(1, 7):
            self.db.record_price(replace(self.p, price=100), self.now-timedelta(days=day))

    def check(self, p=None):
        return evaluate(self.db, self.c, [p or self.p], self.now)

    def test_missing_read_only(self):
        self.assertEqual(self.check().state, 'history_missing')
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM listings').fetchone()[0], 0)

    def test_favorable_and_current_excluded(self):
        self.seed()
        self.db.record_price(self.p, self.now)
        result = self.check()
        self.assertEqual(result.state, 'evidencia_favoravel')
        self.assertEqual([h.window for h in result.windows], [7, 30, 90, 180])
        self.assertEqual(result.windows[1].minimum, 100)
        self.assertEqual(result.windows[1].count, 6)

    def test_variant_separate(self):
        self.seed()
        self.assertEqual(self.check(replace(self.p, identity={'color':'azul'})).state, 'history_missing')

    def test_coupon_and_unavailable(self):
        self.seed()
        for p in (replace(self.p, coupon='TEST'), replace(self.p, unavailable=True)):
            self.assertIn(self.check(p).state, ('incompatible_price', 'requires_refresh'))

    def test_repeated_same_day_insufficient(self):
        for minute in range(10):
            self.db.record_price(replace(self.p, price=100), self.now-timedelta(days=1, minutes=minute))
        self.assertEqual(self.check().state, 'historico_insuficiente')

    def test_inflated_reference(self):
        self.seed()
        self.assertEqual(self.check(replace(self.p, original_price=500)).state, 'possivel_desconto_artificial')
