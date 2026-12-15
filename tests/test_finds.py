import unittest
from dataclasses import replace
from datetime import timedelta

from finds import DEFAULT, Theme, identify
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
