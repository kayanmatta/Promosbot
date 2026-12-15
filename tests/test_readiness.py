import unittest
from dataclasses import replace
from unittest.mock import patch

from content_readiness import Metadata, assess_content
from tests.test_finds import product

URL = "https://images.example.org/a.jpg"


class ReadinessTests(unittest.TestCase):
    def test_absent(self):
        result = assess_content(product())
        self.assertIsNone(result.url_valid)
        self.assertIsNone(result.dimensions)
        self.assertFalse(result.description)

    def test_invalid_urls(self):
        for url in ("file:///x", "http://user@images.example.org", "http://127.0.0.1",
                    "https://[::1]", "http://localhost", "http://127.1", "http://metadata.internal"):
            self.assertFalse(assess_content(product(image_url=url)).url_valid)

    @patch("socket.getaddrinfo", side_effect=AssertionError)
    def test_no_network_or_inference(self, dns):
        result = assess_content(product(image_url=URL))
        self.assertTrue(result.url_valid)
        self.assertIsNone(result.format)
        self.assertIsNone(result.reuse_authorized)
        self.assertIsNone(result.aesthetics)
        dns.assert_not_called()

    def test_metadata(self):
        meta = Metadata("fixture", "Modelo de mesa", URL, 800, 600, "PNG")
        p = product(image_url=URL)
        result = assess_content(p, meta)
        self.assertEqual(result.score, 100)
        self.assertEqual(result.metadata_origin, "fixture")
        self.assertEqual(result.dimensions, (800, 600))
        for changed in (replace(meta, origin=""), replace(meta, width=-1), replace(meta, image_url="x")):
            self.assertIsNone(assess_content(p, changed).dimensions)

    def test_title(self):
        for title in ("PRODUTO EM OFERTA", "🔥🔥🔥", "Produto 123", "promoção promoção"):
            self.assertFalse(assess_content(product(title=title)).title)
