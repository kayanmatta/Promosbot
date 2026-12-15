import unittest
from dataclasses import replace
from datetime import timedelta

from finds import DEFAULT, Theme, identify, score_find
from tests.test_cycle import NOW, offer, settings


def product(**kw):
    return replace(offer(1, 40, None), **dict(dict(title="Luminária de mesa", category="Casa e decoração",
                                                  category_key="home"), **kw))


def match(p, theme=DEFAULT):
    return identify(p, theme, settings(), NOW)


class FindTests(unittest.TestCase):
    def test_without_discount(self):
        self.assertEqual(match(product()).terms, ("luminaria",))
        self.assertTrue(match(product(original_price=80)))

    def test_boundaries(self):
        rule = Theme("Quarto", ["luminaria"], ["home"], 30, 40)
        for price in (30, 40):
            self.assertTrue(match(product(price=price), rule))
        for price in (29, 41, float("nan")):
            self.assertIsNone(match(product(price=price), rule))

    def test_ambiguity(self):
        for title in ("sem luminária", "Luminárias", "capa para luminária", "", "Viral"):
            self.assertIsNone(match(product(title=title)))

    def test_category(self):
        p = product()
        self.assertIsNone(match(p, Theme("Setup", ["luminária"], ["games"])))
        self.assertEqual((p.category, p.category_key), ("Casa e decoração", "home"))

    def test_invalid(self):
        for kw in (dict(currency="USD"), dict(unavailable=True), dict(url="file:///x"),
                   dict(fetched_at=NOW-timedelta(days=90)), dict(refresh_failed=True)):
            self.assertIsNone(match(product(**kw)))

    def test_rules(self):
        for kw in (dict(categories=["x"]), dict(maximum=0), dict(minimum=True)):
            self.assertRaises(ValueError, Theme, "Casa", ["tapete"], **kw)


class FindRankingTests(unittest.TestCase):
    def grade(self, p, rule=DEFAULT, **kw):
        return score_find(p, match(p, rule), settings(), NOW, **kw)

    def test_weights(self):
        for value in ("1,2", "-1,1,0,0,0,100", "1,2,3,4,5,6", "nan,0,0,0,0,0"):
            self.assertTrue(any("FINDS_WEIGHTS" in e for e in settings(finds_weights=value).validate()))

    def test_price_plateau(self):
        self.assertEqual(self.grade(product(price=5)), self.grade(product()))
        self.assertGreater(self.grade(product()).total, self.grade(product(price=99)).total)

    def test_unknown(self):
        result = self.grade(product())
        self.assertIsNone(result.dimensions["content"])
        self.assertEqual(result.dimensions["evidence"], 0)
        self.assertEqual(result.dimensions["distinction"], 0)

    def test_signals(self):
        better = product(title="Luminária dobrável", rating=5, rating_count=100)
        result = self.grade(better, content=100)
        self.assertGreater(result.total, self.grade(product(price=1)).total)
        self.assertTrue(0 <= result.total <= 100)
        self.assertIn("indicio_dobravel", result.reasons)

    def test_context(self):
        p = product()
        rule = Theme("Mesa", ["luminária de mesa"], ["home"], maximum=50)
        self.assertGreater(self.grade(p, rule).dimensions["relevance"], self.grade(p).dimensions["relevance"])
        self.assertLess(self.grade(p, rule).dimensions["price"], self.grade(p).dimensions["price"])
