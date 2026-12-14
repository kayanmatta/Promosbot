import unittest
from datetime import datetime, timezone

from tests import helpers  # noqa: F401
from affiliate import AffiliateLinkBuilder, validate_templates
from formatter import format_html, format_plain, money, shorten
from models import Product


def prod(**kw):
    base = dict(source="mercadolivre", external_id="1", title="Produto", url="https://www.mercadolivre.com.br/p/1",
                price=100.0, original_price=200.0)
    base.update(kw)
    return Product(**base)


class ModelTests(unittest.TestCase):
    def test_discount(self):
        self.assertAlmostEqual(prod().discount_pct, 50.0)
        self.assertEqual(prod(original_price=None).discount_pct, 0.0)
        self.assertEqual(prod(original_price=50).discount_pct, 0.0)

    def test_valid(self):
        self.assertTrue(prod().is_valid())
        self.assertFalse(prod(title="").is_valid())
        self.assertFalse(prod(url="ftp://x").is_valid())
        self.assertFalse(prod(price=0).is_valid())


class FormatterTests(unittest.TestCase):
    def test_money_brazilian(self):
        self.assertEqual(money(1299.9), "R$ 1.299,90")
        self.assertEqual(money(349.0), "R$ 349,00")

    def test_html_escapes_title_and_keeps_tags(self):
        text = format_html(prod(title="<script>Fone & Cia</script>"), "https://x.com/?a=1&b=2")
        self.assertIn("&lt;script&gt;", text)
        self.assertIn("<b>", text)
        self.assertIn("&amp;", text)
        self.assertIn('href="https://x.com/?a=1&amp;b=2"', text)

    def test_link_survives_long_title(self):
        text = format_html(prod(title="x" * 500), "https://link.example/abc")
        self.assertIn("https://link.example/abc", text)

    def test_shorten(self):
        self.assertTrue(shorten("a" * 200).endswith("…"))
        self.assertLessEqual(len(shorten("a" * 200)), 90)

    def test_plain_has_no_tags(self):
        self.assertNotIn("<", format_plain(prod(), "https://x.com"))

    def test_disclosure_added(self):
        self.assertIn("afiliado", format_plain(prod(), "https://x.com", "Links de afiliado"))

    def test_price_context_shown_and_escaped(self):
        p = prod(price_context="25% abaixo da mediana <30d>")
        self.assertIn("25% abaixo da mediana &lt;30d&gt;", format_html(p, "https://x.com"))
        self.assertIn("25% abaixo da mediana <30d>", format_plain(p, "https://x.com"))


class AffiliateTests(unittest.TestCase):
    def test_reject_invalid_destinations(self):
        builder = AffiliateLinkBuilder()
        for url in ("javascript:alert(1)", "http://mercadolivre.com.br/p",
                    "https://user:pass@mercadolivre.com.br/p", "https://mercadolivre.com.br.evil.test/",
                    "https://evilmercadolivre.com.br/", "https://shopee.com.br/p",
                    "https://mercadolivre.com.br:1234/p", "https://[bad"):
            with self.subTest(url=url):
                for field in ("url", "affiliate_url"):
                    with self.assertRaises(ValueError):
                        builder.build(prod(**{field: url}))
        with self.assertRaises(ValueError):
            AffiliateLinkBuilder({"mercadolivre": "https://evil.test/?p={url}"}).build(prod())

    def test_currency_and_affiliation(self):
        for currency in ("USD", "EUR", "ARS"):
            self.assertFalse(prod(currency=currency).is_valid())
        builder = AffiliateLinkBuilder()
        self.assertFalse(builder.build(prod(url="https://meli.la/test?tag=fake")).tracked)
        self.assertFalse(builder.build(prod(affiliate_url="https://mercadolivre.com.br/p")).tracked)
        for host in ("shope.ee", "s.shopee.com.br"):
            item = prod(source="shopee", url="https://shopee.com.br/test",
                        affiliate_url=f"https://{host}/test")
            self.assertTrue(builder.build(item).tracked)

    def test_amazon_tag_added(self):
        p = prod(source="amazon", url="https://www.amazon.com.br/dp/B000000000")
        link = AffiliateLinkBuilder(amazon_tag="minha-20").build(p)
        self.assertTrue(link.tracked)
        self.assertIn("tag=minha-20", link.url)

    def test_ml_matt_tool_keeps_existing_query(self):
        p = prod(url="https://www.mercadolivre.com.br/p/1?foo=bar")
        link = AffiliateLinkBuilder(ml_matt_tool="123").build(p)
        self.assertIn("foo=bar", link.url)
        self.assertIn("matt_tool=123", link.url)

    def test_untracked_when_no_config(self):
        link = AffiliateLinkBuilder().build(prod())
        self.assertFalse(link.tracked)
        self.assertEqual(link.url, "https://www.mercadolivre.com.br/p/1")

    def test_template_encodes_url_per_product(self):
        builder = AffiliateLinkBuilder({"shopee": "https://s.shopee.com.br/?u={url}"})
        link = builder.build(prod(source="shopee", url="https://shopee.com.br/a%20b?x=1"))
        self.assertTrue(link.tracked)
        self.assertIn("https%3A%2F%2Fshopee.com.br", link.url)

    def test_template_without_url_rejected(self):
        errors = validate_templates({"shopee": "https://s.shopee.com.br/FIXO"})
        self.assertEqual(len(errors), 1)
        self.assertIn("{url}", errors[0])


if __name__ == "__main__":
    unittest.main()
