import unittest

from tests import helpers  # noqa: F401
from collectors import CollectorError, MercadoLivreCollector
from config import Settings
from mercadolivre_auth import MlAuthError, MercadoLivreAuth
from storage import SeenStore
from utils import HttpError


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakePost:
    """Simula o endpoint /oauth/token: troca o refresh_token a cada chamada, como o ML faz."""

    def __init__(self, expires_in=21600, fail_status=None):
        self.calls = []
        self.expires_in = expires_in
        self.fail_status = fail_status
        self.counter = 0

    def __call__(self, data):
        self.calls.append(dict(data))
        if self.fail_status:
            raise HttpError(self.fail_status, "invalid_grant")
        self.counter += 1
        return {
            "access_token": f"ACCESS-{self.counter}",
            "refresh_token": f"REFRESH-{self.counter}",
            "expires_in": self.expires_in,
        }


def oauth(store=None, post=None, clock=None, seed="SEED-REFRESH"):
    return MercadoLivreAuth(
        client_id="123", client_secret="SECRET", refresh_token=seed,
        store=store, post=post or FakePost(), clock=clock or FakeClock(),
    )


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")

    def tearDown(self):
        self.store.close()

    def test_first_call_refreshes_and_returns_bearer(self):
        post = FakePost()
        auth = oauth(store=self.store, post=post)
        self.assertEqual(auth.header(), {"Authorization": "Bearer ACCESS-1"})
        self.assertEqual(post.calls[0]["grant_type"], "refresh_token")
        self.assertEqual(post.calls[0]["refresh_token"], "SEED-REFRESH")

    def test_token_is_reused_before_expiry(self):
        post = FakePost()
        clock = FakeClock()
        auth = oauth(store=self.store, post=post, clock=clock)
        auth.header()
        clock.now += 3600  # 1h depois, ainda válido
        auth.header()
        self.assertEqual(len(post.calls), 1)

    def test_refreshes_near_expiry(self):
        post = FakePost(expires_in=21600)
        clock = FakeClock()
        auth = oauth(store=self.store, post=post, clock=clock)
        auth.header()
        clock.now += 21600 - 100  # dentro da margem de 5 minutos
        self.assertEqual(auth.header(), {"Authorization": "Bearer ACCESS-2"})
        self.assertEqual(len(post.calls), 2)

    def test_rotated_refresh_token_is_saved_and_used_next_time(self):
        post = FakePost()
        clock = FakeClock()
        auth = oauth(store=self.store, post=post, clock=clock)
        auth.header()
        clock.now += 30000
        auth.header()
        self.assertEqual(post.calls[1]["refresh_token"], "REFRESH-1")  # o novo, não o do .env

    def test_saved_state_beats_env_seed_on_restart(self):
        post = FakePost()
        oauth(store=self.store, post=post).header()  # grava REFRESH-1 no banco
        post2 = FakePost()
        restarted = oauth(store=self.store, post=post2, seed="SEED-VELHO-DO-ENV")
        restarted.header()  # access_token salvo ainda vale: não renova
        self.assertEqual(post2.calls, [])
        restarted.invalidate()  # força a renovação
        restarted.header()
        self.assertEqual(post2.calls[0]["refresh_token"], "REFRESH-1")  # o salvo, não o do .env

    def test_invalidate_forces_refresh(self):
        post = FakePost()
        auth = oauth(store=self.store, post=post)
        auth.header()
        auth.invalidate()
        self.assertEqual(auth.header(), {"Authorization": "Bearer ACCESS-2"})

    def test_revoked_refresh_token_gives_clear_error_without_secret(self):
        auth = oauth(store=self.store, post=FakePost(fail_status=400))
        with self.assertRaises(MlAuthError) as ctx:
            auth.header()
        self.assertIn("refresh_token", str(ctx.exception))
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_static_token_mode_never_refreshes(self):
        post = FakePost()
        auth = MercadoLivreAuth(access_token="ESTATICO", post=post)
        self.assertEqual(auth.header(), {"Authorization": "Bearer ESTATICO"})
        auth.invalidate()
        self.assertEqual(post.calls, [])

    def test_no_credentials_means_public_request(self):
        self.assertIsNone(MercadoLivreAuth().header())


class CollectorAuthTests(unittest.TestCase):
    def test_401_triggers_one_refresh_and_retry(self):
        class Auth:
            def __init__(self):
                self.invalidated = 0
            def header(self):
                return {"Authorization": "Bearer X"}
            def invalidate(self):
                self.invalidated += 1
        auth = Auth()
        calls = []
        def fetch(url, headers=None):
            calls.append(headers)
            if len(calls) == 1:
                raise HttpError(401)
            return {"results": []}
        MercadoLivreCollector(["a"], auth=auth, fetch=fetch, sleep=lambda s: None).collect()
        self.assertEqual(auth.invalidated, 1)
        self.assertEqual(len(calls), 2)

    def test_auth_failure_becomes_collector_error(self):
        class Broken:
            def header(self):
                raise MlAuthError("Mercado Livre recusou a renovação")
            def invalidate(self):
                pass
        with self.assertRaises(CollectorError) as ctx:
            MercadoLivreCollector(["a"], auth=Broken(), fetch=lambda u, h=None: {}, sleep=lambda s: None).collect()
        self.assertIn("recusou", str(ctx.exception))


class StoreKvTests(unittest.TestCase):
    def test_kv_roundtrip(self):
        store = SeenStore(":memory:")
        self.assertIsNone(store.get_kv("k"))
        store.set_kv("k", "v1")
        store.set_kv("k", "v2")
        self.assertEqual(store.get_kv("k"), "v2")
        store.close()


class ConfigAuthTests(unittest.TestCase):
    def test_client_id_needs_secret(self):
        s = Settings.from_env({"ML_CLIENT_ID": "1", "ML_REFRESH_TOKEN": "r"}, dotenv=None)
        self.assertTrue(any("ML_CLIENT_SECRET" in e for e in s.validate(dry_run=True)))

    def test_client_id_needs_refresh_token(self):
        s = Settings.from_env({"ML_CLIENT_ID": "1", "ML_CLIENT_SECRET": "s"}, dotenv=None)
        self.assertTrue(any("ML_REFRESH_TOKEN" in e for e in s.validate(dry_run=True)))

    def test_static_token_warns_about_expiry(self):
        s = Settings.from_env({"ML_ACCESS_TOKEN": "t"}, dotenv=None)
        self.assertTrue(any("6 horas" in w for w in s.warnings()))

    def test_secrets_include_ml_secret_and_refresh(self):
        s = Settings.from_env({"ML_CLIENT_SECRET": "S1", "ML_REFRESH_TOKEN": "R1"}, dotenv=None)
        self.assertIn("S1", s.secrets())
        self.assertIn("R1", s.secrets())


if __name__ == "__main__":
    unittest.main()
