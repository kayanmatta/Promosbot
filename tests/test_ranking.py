import unittest
from dataclasses import replace
from datetime import timedelta

from pricing import calculate
from ranking import score, weights
from storage import SeenStore
from tests.test_cycle import NOW, offer, settings
from tests.test_commercial import promo


def history(n=15):
    with SeenStore(":memory:") as db:
        p = offer(1, 100)
        db.record_prices(replace(p, fetched_at=NOW - timedelta(days=i+1)) for i in range(n))
        return db.history(listing_id=db.resolve_listing(p).id, before=NOW)


def grade(p, n=15, **kw):
    return score(p, history(n), calculate(p, NOW), "available", settings(), NOW, **kw)


class ScoreTests(unittest.TestCase):
    def test_weights(self):
        for raw in ("1", "0,0,0,0,0,0", "nan,0,0,0,0,100", "-1,1,0,0,0,100"):
            self.assertRaises(ValueError, weights, raw)
            self.assertTrue(any("RANKING_WEIGHTS" in e for e in settings(ranking_weights=raw).validate()))

    def test_missing(self):
        result = grade(offer(1, 5), 0)
        self.assertIsNone(result.dimensions["history"])
        self.assertLess(result.total, 40)

    def test_suspicious(self):
        self.assertLess(grade(offer(1, 99, 300)).total, grade(offer(1)).total)

    def test_limits(self):
        p = replace(offer(1), rating=5, rating_count=1000)
        self.assertLessEqual(grade(p, comparison=100, popularity=100).total, 100)
        self.assertGreater(grade(p).total, grade(offer(1, 95)).total)

    def test_conditional(self):
        p = replace(offer(1, 90), promotion=promo(first_purchase=True))
        self.assertEqual(grade(p).dimensions["saving"], grade(offer(1, 90)).dimensions["saving"])
        self.assertLess(grade(p).total, grade(replace(p, promotion=promo())).total)
