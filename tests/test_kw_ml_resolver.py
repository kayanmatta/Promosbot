import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from kw_ml_resolver import resolve

DIRECT = 'https://produto.mercadolivre.com.br/MLB-123?variation=42'

class ResolverTests(unittest.TestCase):
    def test_direct(self):
        with patch('kw_ml_resolver._addresses') as dns:
            self.assertEqual(resolve(DIRECT), DIRECT)
            dns.assert_not_called()

    def test_redirect(self):
        self.check_redirect(DIRECT + '&matt_tool=99', DIRECT)

    def check_redirect(self, target, expected=None):
        @contextmanager
        def exchange(*args):
            yield SimpleNamespace(status=302, headers={'Location': target})
        with patch('kw_ml_resolver._addresses', return_value=[]), patch('kw_ml_resolver._exchange', side_effect=exchange) as request:
            if expected:
                self.assertEqual(resolve('https://meli.la/abc'), expected)
            else:
                with self.assertRaises(ValueError):
                    resolve('https://meli.la/abc')
            self.assertEqual(request.call_count, 1)

    def test_blocked_targets(self):
        for target in ['https://evil.org/MLB-123', 'http://produto.mercadolivre.com.br/MLB-123', 'https://127.0.0.1/', 'https://www.mercadolivre.com.br/social/other?ref=abc', 'https://produto.mercadolivre.com.br:444/MLB-123']:
            with self.subTest(target=target):
                self.check_redirect(target)

    def test_loop(self):
        @contextmanager
        def exchange(*args):
            yield SimpleNamespace(status=302, headers={'Location': '/abc'})
        with patch('kw_ml_resolver._addresses', return_value=[]), patch('kw_ml_resolver._exchange', side_effect=exchange) as request:
            with self.assertRaises(ValueError):
                resolve('https://meli.la/abc')
            self.assertEqual(request.call_count, 5)
