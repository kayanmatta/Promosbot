import email.message
import io
import json
import unittest
import urllib.error
from unittest import mock

from tests import helpers  # noqa: F401
from utils import HttpError, fetch_json, normalize, open_url, parse_brl, redact


class ParseBrlTests(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_brl("349,90"), 349.9)
        self.assertEqual(parse_brl("R$ 1.299,90"), 1299.9)
        self.assertEqual(parse_brl("349.90"), 349.9)
        self.assertEqual(parse_brl(1299), 1299.0)

    def test_invalid(self):
        self.assertIsNone(parse_brl(None))
        self.assertIsNone(parse_brl(""))
        self.assertIsNone(parse_brl("abc"))
        self.assertIsNone(parse_brl(0))
        self.assertIsNone(parse_brl(True))


class RedactTests(unittest.TestCase):
    def test_token_removed(self):
        text = "error https://api.telegram.org/bot123:SECRET/sendMessage"
        self.assertNotIn("SECRET", redact(text, ["123:SECRET"]))

    def test_normalize(self):
        self.assertEqual(normalize("Fone Bluetooth Ção"), "fone bluetooth cao")


def _http_error(code, headers=None, body=b""):
    msg = email.message.Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError("http://x", code, "err", msg, io.BytesIO(body))


class OpenUrlTests(unittest.TestCase):
    def test_retries_on_429_then_succeeds(self):
        responses = [_http_error(429, {"Retry-After": "2"}), _FakeResponse(b'{"ok": 1}')]
        sleeps = []
        with mock.patch("urllib.request.urlopen", side_effect=responses):
            body = open_url(mock.Mock(), sleep=sleeps.append)
        self.assertEqual(body, b'{"ok": 1}')
        self.assertEqual(sleeps, [2.0])

    def test_telegram_retry_after_in_body(self):
        body = json.dumps({"parameters": {"retry_after": 5}}).encode()
        responses = [_http_error(429, body=body), _FakeResponse(b"{}")]
        sleeps = []
        with mock.patch("urllib.request.urlopen", side_effect=responses):
            open_url(mock.Mock(), sleep=sleeps.append)
        self.assertEqual(sleeps, [5.0])

    def test_4xx_fails_without_retry(self):
        calls = []
        def fake_open(*a, **k):
            calls.append(1)
            raise _http_error(403, body=b"nope")
        with mock.patch("urllib.request.urlopen", side_effect=fake_open):
            with self.assertRaises(HttpError) as ctx:
                open_url(mock.Mock(), sleep=lambda s: None)
        self.assertEqual(ctx.exception.status, 403)
        self.assertEqual(len(calls), 1)

    def test_fetch_json_parses(self):
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(b'{"a": [1]}')):
            self.assertEqual(fetch_json("http://x"), {"a": [1]})


class _FakeResponse:
    def __init__(self, body):
        self._body = body

    def read(self, size):
        chunk, self._body = self._body[:size], self._body[size:]
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


if __name__ == "__main__":
    unittest.main()
