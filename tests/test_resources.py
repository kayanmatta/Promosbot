import gzip
import io
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

from tests import helpers  # noqa: F401
from collectors import AwinFeedCollector, parse_feed
from config import Settings
from image_download import download
from limits import InvalidContent, Limits, bounded_read, limits
from tests.test_awin import CSV
from tests.test_shopee_and_ranking import collector, feed
from utils import fetch_json


class Response(io.BytesIO):
    def __init__(self, body, size=None):
        super().__init__(body)
        self.headers = {} if size is None else {"Content-Length": size}


class ResourceTests(unittest.TestCase):
    def test_content_length_and_stream_limit(self):
        for size in (None, "1", "9", "-1", "bad"):
            response = Response(b"123456789", size)
            with self.assertRaises(InvalidContent):
                bounded_read(response, 5, float("inf"))
            self.assertLessEqual(response.tell(), 6)
        with self.assertRaises(InvalidContent):
            bounded_read(Response(b"123", "4"), 5, float("inf"))
        self.assertEqual(bounded_read(Response(b"123", "3"), 3, float("inf")), b"123")

    def test_slow_stream_exceeds_deadline(self):
        with patch("limits.time.monotonic", side_effect=[0, 3]), self.assertRaises(TimeoutError):
            bounded_read(Response(b"x"), 20, 2)

    def test_json_and_image_caps(self):
        token = limits.set(Limits(json_bytes=3))
        self.addCleanup(limits.reset, token)
        with patch("urllib.request.urlopen", return_value=Response(b"1234")), self.assertRaises(InvalidContent):
            fetch_json("https://example.invalid")
        with patch("urllib.request.urlopen", return_value=Response(b"not-image")), self.assertRaises(InvalidContent):
            download("https://example.invalid", 100, 5)

    def test_separate_gzip_limits(self):
        for policy in (Limits(feed_bytes=8), Limits(expanded_bytes=128)):
            token = limits.set(policy)
            try:
                with self.assertRaises(InvalidContent):
                    parse_feed(gzip.compress(b"x" * 50000))
            finally:
                limits.reset(token)

    def test_dtd_depth_and_malformed_input(self):
        for raw in (b'<!DOCTYPE x [<!ENTITY a "hi">]><x>&a;</x>', b'<x>' * 65 + b'</x>' * 65,
                    b'<!DOCTYPE x SYSTEM "file:///invalid"><x/>', b'<html/>', b'bad', b'<product>'):
            with self.assertRaises((InvalidContent, ET.ParseError)):
                parse_feed(raw)

    def test_invalid_refresh_keeps_original_cache(self):
        clock = Mock(side_effect=[0, 99999])
        awin = AwinFeedCollector("shop", "fake", [], clock=clock,
                                 fetch=Mock(side_effect=[CSV.encode(), b"<html/>"]))
        self.assertEqual(awin.collect(), awin.collect())
        shopee = collector(feed(), clock=Mock(side_effect=[0, 99999]))
        shopee._fetch = Mock(side_effect=[feed(), b"broken"])
        self.assertEqual(shopee.collect(), shopee.collect())

    def test_entity_in_valid_product_and_empty_refresh(self):
        xml = (b'<!DOCTYPE product [<!ENTITY a "test">]><product><product_name>&a;</product_name>'
               b'<search_price>2</search_price></product>')
        with self.assertRaisesRegex(InvalidContent, "DTD"):
            parse_feed(xml)
        c = AwinFeedCollector("shop", "fake", [], clock=Mock(side_effect=[0, 99999]),
                              fetch=Mock(side_effect=[CSV.encode(), CSV.splitlines()[0].encode()]))
        self.assertEqual(c.collect(), c.collect())

    def test_invalid_config(self):
        for name in ("JSON_BYTES", "FEED_BYTES", "EXPANDED_BYTES", "IMAGE_BYTES", "TIMEOUT_SECONDS"):
            key = "DOWNLOAD_" + name
            for raw in ("0", "no", "9999999999"):
                s = Settings.from_env({key: raw}, dotenv=None)
                self.assertTrue(any(key in e for e in s.validate(dry_run=True)))
