import unittest
from dataclasses import replace
from decimal import Decimal

from commercial import Terms, attach
from pricing import calculate
from tests.test_cycle import NOW, offer
from tests.test_commercial import deal
from storage import SeenStore


def terms(**kw):
    return Terms("fixture", NOW.isoformat(), **kw)


class PriceTests(unittest.TestCase):
    def test_rounding(self):
        p = replace(deal(percent="50"), price=10.01)
        result = calculate(p, NOW)
        self.assertEqual(result.discount, Decimal("5.01"))
        self.assertEqual(result.subtotal, 5)

    def test_cap(self):
        self.assertEqual(calculate(deal(cap="2"), NOW).discount, 2)
        self.assertEqual(calculate(deal(percent=None, fixed="99"), NOW).subtotal, 0)
        self.assertEqual(calculate(deal(minimum="51"), NOW).discount, 0)

    def test_conditional_and_freight(self):
        p = replace(deal(first_purchase=True), terms=terms(shipping="9", cashback="4"))
        result = calculate(p, NOW)
        self.assertEqual((result.conditional_total, result.cashback), (54, 4))
        self.assertIsNone(result.confirmed_total)
        self.assertIsNone(calculate(offer(1), NOW).confirmed_total)
        self.assertEqual(calculate(replace(offer(1), terms=terms(shipping=0)), NOW).confirmed_total, 50)

    def test_payment(self):
        p = replace(deal(), terms=terms(pix="40", installment_total="54", cash="42", shipping=0))
        self.assertEqual(calculate(p, NOW, payment="pix").conditional_total, 40)
        self.assertEqual(calculate(p, NOW, payment="installment_total").base, 54)
        self.assertEqual(calculate(p, NOW, payment="cash").base, 42)
        self.assertEqual(calculate(p, NOW).confirmed_total, 45)

    def test_payment_scope(self):
        p = replace(deal(payment="pix", stackable=True), terms=terms(pix="40"))
        self.assertEqual(calculate(p, NOW).discount, 0)
        self.assertEqual(calculate(p, NOW, payment="pix").subtotal, 36)
        p.terms = terms(included_coupon=True)
        self.assertEqual(calculate(p, NOW).discount, 0)

    def test_no_assumed_installments(self):
        p = offer(1)
        attach(p, {"terms": {"origin": "fixture", "installment": 5}})
        self.assertTrue(p.commercial_error)
        with self.assertRaises(ValueError):
            calculate(p, NOW, payment="installment_total")

    def test_advertised_history(self):
        p = replace(deal(), terms=terms(shipping="5", shipping_region="SP"))
        self.assertIsNone(calculate(p, NOW).shipping)
        self.assertEqual(calculate(p, NOW, region="SP").conditional_total, 50)
        with SeenStore(":memory:") as db:
            db.record_prices([p])
            self.assertEqual(db.conn.execute("SELECT price FROM observations").fetchone()[0], 50)
            db.save_backlog([p])
            self.assertEqual(db.load_backlog()[0].terms, p.terms)
