import unittest
from types import SimpleNamespace
from kw_ml_urls import normalize, experimental_link


class MLUrlsTests(unittest.TestCase):
    def test_tracking_preserves_variant(self):
        url = 'https://produto.mercadolivre.com.br/MLB-123?variation=42&matt_tool=99&ref=opaque'
        self.assertEqual(normalize(url), 'https://produto.mercadolivre.com.br/MLB-123?variation=42')

    def test_unsafe(self):
        for url in ('http://produto.mercadolivre.com.br/MLB-123',
                    'https://127.0.0.1/MLB-123', 'https://meli.la/x',
                    'https://produto.mercadolivre.com.br.evil.org/MLB-123'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                normalize(url)

    def test_experimental(self):
        result = experimental_link('https://produto.mercadolivre.com.br/MLB-123?ref=other',
                                   SimpleNamespace(ml_matt_word='ours', ml_matt_tool='123'))
        self.assertIn('matt_word=ours', result)
        self.assertNotIn('ref=', result)
