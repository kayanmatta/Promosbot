import io
import socket
import unittest
import urllib.request
from unittest.mock import patch

from tests import helpers  # noqa: F401
from image_download import download
from outbound import BlockedRedirect, BlockedURL, open_request, parse_url
from utils import fetch_bytes, fetch_json


def answer(ip):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    return family, socket.SOCK_STREAM, 6, "", (ip, 443)


class Reply(io.BytesIO):
    def __init__(self, location=None, content=b"{}"):
        super().__init__(content)
        self.status = 302 if location else 200
        self.headers = {"Location": location} if location else {}


class WireTests(unittest.TestCase):
    def test_pinned_socket_http_request_and_host(self):
        from unittest.mock import MagicMock

        peer = MagicMock()
        peer.getpeername.return_value = ("93.184.216.34", 8080)
        peer.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
        with patch("outbound.socket.getaddrinfo", return_value=[answer("93.184.216.34")]) as dns, \
                patch("outbound.socket.socket", return_value=peer):
            self.assertEqual(fetch_json("http://example.org:8080/api?q=test"), {})
        dns.assert_called_once()
        wire = peer.sendall.call_args.args[0]
        self.assertIn(b"Host: example.org:8080\r\n", wire)
        self.assertIn(b"GET /api?q=test HTTP/1.1", wire)


class OutboundTests(unittest.TestCase):
    def setUp(self):
        self.dns = self.guard("outbound.socket.getaddrinfo")
        self.dns.return_value = [answer("93.184.216.34")]
        self.socket = self.guard("outbound.socket.socket").return_value
        self.socket.getpeername.return_value = ("93.184.216.34", 443)
        self.tls = self.guard("outbound.ssl.create_default_context").return_value
        self.conn = self.guard("outbound.http.client.HTTPConnection").return_value
        self.conn.getresponse.return_value = Reply()

    def guard(self, name):
        patcher = patch(name)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_invalid_schemes_authorities_and_metadata(self):
        for url in ("file:///example", "ftp://example.org", "https://user:pass@example.org/",
                    "http://localhost.", "http://metadata.google.internal/", "http://[fe80::1%25dev]/",
                    "http://x\\@example.org", "https://example.org:99999"):
            with self.subTest(url=url), self.assertRaises(BlockedURL):
                parse_url(url)
        self.dns.assert_not_called()

    def test_non_public_and_mixed_answers(self):
        for ip in ("::1", "::", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "::ffff:192.168.1.2",
                   "2001:db8::1", "ff02::1", "64:ff9b::a00:1", "0.0.0.0", "127.0.0.1", "10.1.2.3",
                   "169.254.169.254", "168.63.129.16", "100.100.100.200", "192.0.2.1", "224.0.0.1"):
            self.dns.return_value = [answer("93.184.216.34"), answer(ip)]
            with self.subTest(ip=ip), self.assertRaises(BlockedURL):
                fetch_bytes("https://example.org")
        self.socket.connect.assert_not_called()

    def test_dns_pinned_and_hostname_preserved(self):
        self.dns.side_effect = [[answer("93.184.216.34")], [answer("127.0.0.1")]]
        self.assertEqual(fetch_json("https://example.org/api"), {})
        self.socket.connect.assert_called_once_with(("93.184.216.34", 443))
        self.tls.wrap_socket.assert_called_once_with(self.socket, server_hostname="example.org")
        self.dns.assert_called_once()

    def test_public_ipv6_image(self):
        ip = "2606:4700:4700::1111"
        self.dns.return_value = [answer(ip)]
        self.socket.getpeername.return_value = (ip, 443, 0, 0)
        self.conn.getresponse.return_value = Reply(content=b"\xff\xd8\xffmock")
        self.assertTrue(download("https://images.example.org/p", 100, 5))
        self.socket.connect.assert_called_once_with((ip, 443))

    def test_wrong_peer_aborts_before_http(self):
        self.socket.getpeername.return_value = ("127.0.0.1", 443)
        with self.assertRaises(BlockedURL):
            fetch_json("https://example.org")
        self.conn.request.assert_not_called()

    def test_redirect_rechecks_dns_even_same_host(self):
        self.dns.side_effect = [[answer("93.184.216.34")], [answer("10.0.0.1")]]
        self.conn.getresponse.return_value = Reply("/image")
        with self.assertRaises(BlockedRedirect):
            download("https://images.example.org/start", 100, 5)
        self.assertEqual(self.socket.connect.call_count, 1)

    def test_redirect_drops_auth_headers(self):
        self.conn.getresponse.side_effect = [Reply("https://cdn.example.org/path"), Reply()]
        headers = {"Authorization": "Bearer fake", "Cookie": "dummy", "apikey": "dummy"}
        self.assertEqual(fetch_json("https://example.org/source", headers=headers), {})
        first, second = self.conn.request.call_args_list
        self.assertIn("Authorization", first.kwargs["headers"])
        self.assertEqual(set(second.kwargs["headers"]), {"User-agent", "Accept"})

    def test_post_and_downgrade_do_not_follow_redirects(self):
        for data in (None, b"sample"):
            self.conn.getresponse.return_value = Reply("http://example.org/next")
            with self.assertRaises(BlockedURL):
                with open_request(urllib.request.Request("https://example.org", data=data), timeout=5):
                    self.fail()
        self.assertEqual(self.socket.connect.call_count, 2)

    def test_only_literal_configured_evolution_endpoint(self):
        self.dns.return_value = [answer("192.168.1.1")]
        self.socket.getpeername.return_value = ("192.168.1.1", 8080)
        base = "http://192.168.1.1:8080"
        req = urllib.request.Request(base + "/message/sendText/test", data=b"{}")
        with self.assertRaises(BlockedURL):
            fetch_bytes(req.full_url)
        with open_request(req, timeout=5, evolution=base) as response:
            self.assertEqual(response.status, 200)
        with self.assertRaises(BlockedURL):
            with open_request(req, timeout=5, evolution="http://192.168.1.2:8080"):
                self.fail()
