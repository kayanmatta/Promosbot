import unittest
from unittest import mock

from tests import helpers  # noqa: F401
from notifiers import TelegramChannel


class _Resp:
    def __init__(self, body):
        self._b = body
    def read(self, size):
        chunk, self._b = self._b[:size], self._b[size:]
        return chunk
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


class TelegramWireTests(unittest.TestCase):
    def test_parse_mode_html_is_sent(self):
        seen = []
        def fake(req, timeout=None):
            self.assertEqual(req.get_header("Content-type"), "application/x-www-form-urlencoded")
            seen.append(req.data.decode())
            return _Resp(b'{"ok": true}')
        ch = TelegramChannel("123:SECRET", "-100")
        with mock.patch("utils.open_request", side_effect=fake):
            result = ch.send("<b>oi</b>")
        self.assertTrue(result.ok)
        self.assertIn("parse_mode=HTML", seen[0])

    def test_dry_run_makes_no_request(self):
        ch = TelegramChannel("", "", dry_run=True)
        with mock.patch("utils.open_request") as opened:
            result = ch.send("texto")
        opened.assert_not_called()
        self.assertTrue(result.ok and result.dry_run)

    @mock.patch("notifiers.download", return_value=b"image")
    def test_timeout_after_photo_does_not_trigger_another_send(self, image):
        ch = TelegramChannel("test", "chat")
        with mock.patch("utils.open_request", side_effect=TimeoutError()) as opened:
            result = ch.send("texto", "https://example.invalid/image")
        opened.assert_called_once()
        self.assertFalse(result.ok)
        self.assertTrue(result.uncertain)

    def test_error_is_redacted(self):
        import urllib.error, io, email.message
        err = urllib.error.HTTPError("u", 401, "x", email.message.Message(), io.BytesIO(b'{"description":"Unauthorized 123:SECRET"}'))
        ch = TelegramChannel("123:SECRET", "-100")
        with mock.patch("utils.open_request", side_effect=err):
            result = ch.send("x")
        self.assertFalse(result.ok)
        self.assertFalse(result.uncertain)
        self.assertNotIn("SECRET", result.error)


if __name__ == "__main__":
    unittest.main()
