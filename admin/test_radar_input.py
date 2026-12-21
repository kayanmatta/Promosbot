import unittest
from unittest.mock import patch
from .radar_input import interpret, interpret_batch


class RadarInputTests(unittest.TestCase):
    def test_message(self):
        with patch('socket.getaddrinfo', side_effect=AssertionError):
            result = interpret('🔥 Samsung Galaxy Fit3\nDe R$ 299,90 por R$ 152,10 no Pix\nCupom: PROMO10\nhttps://meli.la/exemplo')
        self.assertEqual(result['campos']['preco'], '152.10')
        self.assertEqual(result['campos']['referencia'], '299.90')
        self.assertEqual(result['campos']['nome'], 'Samsung Galaxy Fit3')
        self.assertEqual(result['campos']['cupom'], 'PROMO10')
        self.assertNotIn('afiliado', result['campos'])
        self.assertFalse(result['publicavel'])

    def test_catalog_not_listing(self):
        result = interpret('Produto\nhttps://www.mercadolivre.com.br/p/MLB123')
        self.assertNotIn('anuncio', result['campos'])
        self.assertEqual(result['links'][0]['tipo'], 'catalogo')

    def test_listing(self):
        result = interpret('Produto\nPor R$ 1.299,90\nhttps://produto.mercadolivre.com.br/MLB-123-produto')
        self.assertEqual(result['campos']['anuncio'], 'MLB123')
        self.assertEqual(result['campos']['preco'], '1299.90')

    def test_multiple(self):
        self.assertEqual(interpret('https://meli.la/a https://meli.la/b')['campos'], {})

    def test_bad_host(self):
        self.assertEqual(interpret('https://meli.la.evil.invalid/a')['campos'], {})

    def test_secret(self):
        with self.assertRaises(ValueError):
            interpret('token=example')

    def test_ambiguous(self):
        result = interpret('Produto\nR$ 20,00 a R$ 40,00\nhttps://meli.la/a')
        self.assertNotIn('preco', result['campos'])


    def test_batch_isolation(self):
        rows = interpret_batch('Produto A\nPor R$ 10,00\nhttps://meli.la/a\n---\nProduto B\nPor R$ 20,00\nhttps://meli.la/b')
        self.assertEqual([r['campos']['preco'] for r in rows], ['10.00','20.00'])
        self.assertTrue(all(r['importavel'] for r in rows))
        self.assertTrue(all('afiliado' not in r['campos'] for r in rows))

    def test_batch_duplicate_and_invalid(self):
        offer = 'Produto\nhttps://meli.la/a'
        rows = interpret_batch(offer+'\n---\n'+offer+'\n---\ntoken=private')
        self.assertEqual([r['importavel'] for r in rows], [True,False,False])
        self.assertNotIn('private',str(rows))

    def test_batch_limits_and_ambiguity(self):
        with self.assertRaises(ValueError):
            interpret_batch('\n---\n'.join(['x']*21))
        self.assertFalse(interpret_batch('Produto\nhttps://meli.la/a https://meli.la/b')[0]['importavel'])

    def test_received_and_classification(self):
        result = interpret('Samsung Galaxy Fit3\nPor R$ 152,10\nhttps://meli.la/a')
        fields = result['campos']
        self.assertEqual(fields['recebido_link'], 'https://meli.la/a')
        self.assertEqual(fields['categoria'], 'Smartwatches')
        self.assertEqual(fields['modelo'], 'Galaxy Fit3')
        self.assertNotIn('original', fields)
        self.assertNotIn('afiliado', fields)
        self.assertEqual(interpret('Creatina 300g\nhttps://meli.la/b')['campos']['categoria'], 'Produtos para academia')
        self.assertNotIn('categoria', interpret('Pulseira para Samsung Galaxy Fit3\nhttps://meli.la/c')['campos'])
