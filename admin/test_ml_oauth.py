import base64
import hashlib
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
import pyotp
from cryptography.fernet import Fernet

from mercadolivre_auth import MlAuthError, TOKEN_URL
from utils import HttpError
from .auth import Auth
from .discovery import environment
from .ml_oauth import MercadoOAuth, REDIRECT
from .server import create_app, ORIGIN


def config():
    return dict(ML_ADMIN_CLIENT_ID="123", ML_ADMIN_CLIENT_SECRET="synthetic-private",
                ML_ADMIN_REDIRECT_URI=REDIRECT, ML_ADMIN_TOKEN_KEY=Fernet.generate_key().decode())


def tokens(n=1):
    return dict(access_token=f"synthetic-access-{n}", refresh_token=f"synthetic-refresh-{n}",
                scope="offline_access read", token_type="bearer", expires_in=3600)


def params(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


class OAuthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.now = 10000
        self.env = config()
        self.post = Mock(return_value=tokens())
        self.ml = self.service()

    def service(self):
        return MercadoOAuth(self.folder, self.env, post=self.post, clock=lambda: self.now)

    def start(self):
        return params(self.ml.start("session"))["state"]

    def grant(self):
        self.ml.complete("session", self.start(), "synthetic-code")

    def test_configuration(self):
        self.assertEqual(MercadoOAuth(self.folder, {}).status()["configuration"], "absent")
        for key, val in (("CLIENT_ID", "bad"), ("CLIENT_SECRET", ""), ("TOKEN_KEY", "bad"),
                         ("REDIRECT_URI", REDIRECT + "?next=x"), ("REDIRECT_URI", "https://example.org")):
            ml = MercadoOAuth(self.folder, self.env | {"ML_ADMIN_" + key: val})
            self.assertEqual(ml.status()["configuration"], "invalid")
            with self.assertRaises(MlAuthError):
                ml.start("session")

    def test_isolation(self):
        with patch.dict("os.environ", self.env | {"SHOPEE_API_ENABLED": "true"}, clear=True), \
                patch("admin.discovery.load_dotenv"):
            self.assertEqual(environment(oauth=True), self.env)
            self.assertEqual(environment(), {"SHOPEE_API_ENABLED": "true"})

    def test_pkce_storage_and_restart(self):
        url = self.ml.start("session")
        self.assertTrue(url.startswith("https://auth.mercadolivre.com.br/authorization?"))
        p = params(url)
        self.ml.complete("session", p["state"], "test-code")
        body = self.post.call_args.args[0]
        self.assertEqual(body["redirect_uri"], REDIRECT)
        self.assertEqual(p["code_challenge_method"], "S256")
        raw = hashlib.sha256(body["code_verifier"].encode()).digest()
        self.assertEqual(p["code_challenge"], base64.urlsafe_b64encode(raw).decode().rstrip("="))
        self.assertEqual(self.service().token(), tokens()["access_token"])
        for output in (url, self.ml.path.read_text(), json.dumps(self.ml.status())):
            self.assertNotIn("synthetic-", output)
            self.assertNotIn(body["code_verifier"], output)

    def test_invalid_state_session_code_and_replay(self):
        state = self.start()
        for session, attempt, code in (("session", "bad", "code"), ("other", state, "code"),
                                       ("session", state, "x\r\n"), ("session", state, "code")):
            with self.assertRaises(MlAuthError):
                self.ml.complete(session, attempt, code)
        state = self.start()
        self.now += 300
        with self.assertRaises(MlAuthError):
            self.ml.complete("session", state, "test")
        self.post.assert_not_called()
        state = self.start()
        self.ml.complete("session", state, "test")
        with self.assertRaises(MlAuthError):
            self.ml.complete("session", state, "test")
        self.post.assert_called_once()

    def test_concurrent_rotation(self):
        self.grant()
        self.now += 3601
        self.assertEqual(self.ml.status()["authentication"], "expired")
        self.post.return_value = tokens(2)
        with ThreadPoolExecutor(4) as pool:
            values = list(pool.map(lambda _: self.service().token(), range(4)))
        self.assertEqual(values, [tokens(2)["access_token"]] * 4)
        self.assertEqual(self.post.call_count, 2)
        self.now += 3601
        self.post.return_value = tokens(3)
        self.ml.token()
        self.assertEqual(self.post.call_args.args[0]["refresh_token"], tokens(2)["refresh_token"])

    def test_no_offline_access(self):
        self.post.return_value = dict(tokens(), scope="read", refresh_token=None)
        self.grant()
        self.now += 3600
        with self.assertRaises(MlAuthError):
            self.ml.token()
        self.post.assert_called_once()

    def test_local_revocation_and_tampering(self):
        self.grant()
        self.ml.revoke()
        self.assertEqual(self.service().status()["authentication"], "revoked")
        with self.assertRaises(MlAuthError):
            self.service().token()
        self.ml.path.write_bytes(b"bad")
        with self.assertRaises(MlAuthError):
            self.start()

    def test_http_and_timeout(self):
        for status in (400, 401, 403, 404, 429, 500, 503, None):
            self.post.side_effect = HttpError(status, "synthetic-private") if status else TimeoutError("synthetic-private")
            with self.assertRaises(MlAuthError) as error:
                self.grant()
            self.assertNotIn("synthetic", str(error.exception))
            self.assertEqual(self.ml.status()["last_error"], f"http_{status}" if status else "timeout")

    def test_uncertain_rotation_not_replayed(self):
        self.grant()
        self.now += 3600
        self.post.side_effect = HttpError(400)
        for _ in range(2):
            with self.assertRaises(MlAuthError):
                self.service().token()
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(self.ml.status()["authentication"], "reauthorize")

    def test_bad_payloads(self):
        for payload in (None, [], {}, dict(tokens(), expires_in=True), dict(tokens(), access_token="x\n"),
                        dict(tokens(), refresh_token=None), dict(tokens(), token_type="other")):
            self.post.return_value = payload
            with self.assertRaises(MlAuthError):
                self.grant()
        self.grant_with_invalid_json()

    @patch("mercadolivre_auth.open_url", return_value=b"not json")
    def grant_with_invalid_json(self, send):
        self.ml = MercadoOAuth(self.folder, self.env)
        with self.assertRaises(MlAuthError):
            self.grant()
        self.assertEqual(send.call_args.args[0].full_url, TOKEN_URL)
        self.assertEqual(send.call_args.kwargs["retries"], 1)
        self.assertEqual(send.call_args.kwargs["max_bytes"], 32768)


class OAuthRoutes(unittest.IsolatedAsyncioTestCase):
    async def test_session_csrf_and_callback(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = 1800000000
            auth = Auth(Path(tmp), lambda: now)
            otp = pyotp.TOTP(pyotp.random_base32())
            auth.provision("kayan", "synthetic-password", otp.secret, otp.at(now))
            now += 30
            app = create_app(auth, ml_env=config())
            headers = {"origin": ORIGIN, "x-kw-request": "admin"}
            async with httpx.AsyncClient(base_url=ORIGIN, transport=httpx.ASGITransport(app=app)) as c:
                self.assertEqual((await c.get("/api/ml/status")).status_code, 401)
                self.assertEqual((await c.post("/api/ml/start", headers=headers, json={})).status_code, 401)
                await c.post("/api/login", headers=headers, json=dict(username="kayan",
                             password="synthetic-password", code=otp.at(now)))
                self.assertEqual((await c.post("/api/ml/start", json={})).status_code, 403)
                start = await c.post("/api/ml/start", headers=headers, json={})
                state = params(start.json()["url"])["state"]
                callback = await c.get(REDIRECT + "?code=test-code&state=" + state)
                self.assertNotIn("test-code", callback.text)
                self.assertIn("no-store", callback.headers["cache-control"])
                body = dict(state=state, code="test-code")
                with patch("mercadolivre_auth.open_url", return_value=json.dumps(tokens()).encode()) as net:
                    result = await c.post("/api/ml/finish", json=body, headers=headers)
                    self.assertEqual(result.json()["authentication"], "valid")
                    self.assertNotIn("synthetic", result.text)
                    self.assertEqual((await c.post("/api/ml/finish", json=body, headers=headers)).status_code, 400)
                    net.assert_called_once()
                revoked = await c.post("/api/ml/revoke", json={}, headers=headers)
                self.assertEqual(revoked.json()["authentication"], "revoked")
