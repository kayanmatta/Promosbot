import unittest
from dataclasses import replace
from datetime import timedelta

from commercial import Coupon, eligibility, attach
from storage import SeenStore
from tests.test_cycle import NOW, offer


def promo(**kw):
    base = dict(code="TESTE", source="mercadolivre", origin="fixture", percent="10",
                verified_at=NOW.isoformat(), applies_to_advertised=True)
    return Coupon(**dict(base, **kw))


def deal(**kw):
    return replace(offer(1), promotion=promo(**kw))


class CouponTests(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(eligibility(deal(starts=NOW.isoformat()), NOW), "confirmed")
        self.assertEqual(eligibility(deal(expires=NOW.isoformat()), NOW), "expired")
        self.assertEqual(eligibility(deal(starts=(NOW + timedelta(days=1)).isoformat()), NOW), "inactive")

    def test_conditions(self):
        for key in ("first_purchase", "selected", "app"):
            self.assertEqual(eligibility(deal(**{key: True}), NOW), "conditional")
        self.assertEqual(eligibility(deal(uses=1), NOW), "conditional")
        self.assertEqual(eligibility(deal(payment="pix"), NOW, payment="cash"), "invalid")

    def test_scope(self):
        self.assertEqual(eligibility(deal(products=["2"]), NOW), "invalid")
        self.assertEqual(eligibility(deal(seller="seller"), NOW), "unknown")
        self.assertEqual(eligibility(deal(categories=["games"]), NOW), "unknown")
        self.assertEqual(eligibility(deal(source="shop"), NOW), "invalid")
        self.assertEqual(eligibility(deal(), NOW, combined=True), "invalid")

    def test_limits(self):
        for kw in (dict(percent=101), dict(fixed="1"), dict(minimum="51"), dict(quantity=2)):
            self.assertEqual(eligibility(deal(**kw), NOW), "invalid")
        self.assertEqual(eligibility(deal(quantity=2), NOW, quantity=2), "conditional")

    def test_incomplete(self):
        self.assertEqual(eligibility(offer(1), NOW), "absent")
        self.assertEqual(eligibility(deal(verified_at=None), NOW), "reported")
        self.assertEqual(eligibility(deal(percent=None), NOW), "unknown")
        self.assertEqual(eligibility(deal(applies_to_advertised=None), NOW), "unknown")
        p = offer(1)
        attach(p, {"promotion": {"code": "?"}})
        self.assertFalse(p.is_valid())

    def test_queue(self):
        p = deal(products=["1"], minimum="49.00", first_purchase=True)
        with SeenStore(":memory:") as db:
            db.save_backlog([p])
            self.assertEqual(db.load_backlog()[0].promotion, p.promotion)
