import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from config import Settings
from main import PrivateLog, SafeFormatter
from mercadolivre_auth import MercadoLivreAuth, MlAuthError
from notifiers import worker_environment
from storage import SeenStore
from utils import HttpError, oauth_tokens, redact


class SecretTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(oauth_tokens.reset, oauth_tokens.set(()))

    def test_url_and_parameters(self):
        value = redact('https://user:pass@example.org/key?x=private Bearer abc123 '
                       '{"refresh_token": "hidden"} api_key=sample a%2Fb', ["a/b"])
        for item in ("pass", "private", "abc123", "hidden", "sample", "a%2Fb"):
            self.assertNotIn(item, value)

    def test_settings(self):
        settings = Settings(awin_feeds={"test": "fake-feed"}, ml_refresh_token="fake-token")
        for value in ("fake-feed", "fake-token"):
            self.assertNotIn(value, repr(settings))
            self.assertIn(value, settings.secrets())

    def test_rotated_and_saved_tokens(self):
        with SeenStore(":memory:") as store:
            auth = MercadoLivreAuth(client_id="id", client_secret="secret", refresh_token="seed",
                                    store=store, post=lambda _: dict(access_token="new-access",
                                                                   refresh_token="new-refresh"))
            self.assertEqual(auth.token(), "new-access")
            for restart in (False, True):
                if restart:
                    oauth_tokens.set(())
                    MercadoLivreAuth(store=store)
                self.assertEqual(redact("new-access new-refresh"), "*** ***")

    def test_exception_log(self):
        try:
            raise ValueError("fake-password\nhttps://example.org/hidden")
        except ValueError:
            record = logging.LogRecord("test", 40, "", 1, "failure", (), sys.exc_info())
        line = SafeFormatter(["fake-password"]).format(record)
        for item in ("fake-password", "hidden", "\n"):
            self.assertNotIn(item, line)

    def test_provider_errors(self):
        error = HttpError(401, "echo-secret")
        self.assertNotIn("echo-secret", str(error) + error.detail)

        def fail(_):
            raise OSError("echo-secret")

        auth = MercadoLivreAuth(client_id="id", client_secret="secret", refresh_token="seed", post=fail)
        with self.assertRaises(MlAuthError) as caught:
            auth.token()
        self.assertNotIn("echo-secret", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)

    def test_worker_allowlist(self):
        with patch.dict(os.environ, {"PATH": "path", "SYSTEMROOT": "root", "NODE_OPTIONS": "unsafe",
                                     "ML_ACCESS_TOKEN": "secret", "PRIVATE_FEED": "url"}, clear=True):
            self.assertEqual(worker_environment(), {"PATH": "path", "SYSTEMROOT": "root",
                                                    "PROMO_PYTHON": sys.executable})

    def test_private_files_and_rotation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            with SeenStore(str(path / "temporary.sqlite")):
                handler = PrivateLog(path / "temporary.log", backupCount=1)
                try:
                    handler.doRollover()
                finally:
                    handler.close()
                self.assertTrue((path / "temporary.log.1").exists())
                if os.name == "posix":
                    for file in path.iterdir():
                        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
