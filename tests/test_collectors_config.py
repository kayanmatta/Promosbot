import unittest

from tests import helpers  # noqa: F401
from collectors import CollectorError, GenericJsonCollector, MercadoLivreCollector, matches_queries
from config import Settings, load_dotenv
from utils import HttpError
from pathlib import Path
import tempfile


class MercadoLivreCollectorTests(unittest.TestCase):
    def test_403_raises_clear_error_immediately(self):
        calls = []
        def fetch(url, headers=None):
            calls.append(url)
            raise HttpError(403)
        c = MercadoLivreCollector(["a", "b"], fetch=fetch, sleep=lambda s: None)
        with self.assertRaises(CollectorError) as ctx:
            c.collect()
        self.assertIn("403", str(ctx.exception))
        self.assertEqual(len(calls), 1)

    def test_partial_failure_keeps_good_results(self):
        def fetch(url, headers=None):
            if "q=bad" in url:
                raise OSError("timeout")
            return {"results": [{"id": "MLB1", "title": "Fone", "permalink": "https://ml/1",
                                 "price": 50, "original_price": 100, "thumbnail": "t.jpg"}]}
        c = MercadoLivreCollector(["bad", "good"], fetch=fetch, sleep=lambda s: None)
        products = c.collect()
        self.assertEqual(len(products), 1)
        self.assertAlmostEqual(products[0].discount_pct, 50.0)

    def test_all_queries_failing_raises(self):
        def fetch(url, headers=None):
            raise OSError("down")
        with self.assertRaises(CollectorError):
            MercadoLivreCollector(["a"], fetch=fetch, sleep=lambda s: None).collect()

    def test_pause_between_queries(self):
        sleeps = []
        def fetch(url, headers=None):
            return {"results": []}
        MercadoLivreCollector(["a", "b", "c"], fetch=fetch, pause=2, sleep=sleeps.append).collect()
        self.assertEqual(sleeps, [2, 2])


class GenericCollectorTests(unittest.TestCase):
    def test_filters_by_queries_and_parses_brl(self):
        data = [
            {"id": "1", "title": "Air Fryer Mondial 5L", "url": "https://s/1", "price": "R$ 299,90", "original_price": "R$ 499,90"},
            {"id": "2", "title": "Capinha de celular", "url": "https://s/2", "price": "19,90"},
        ]
        c = GenericJsonCollector("shopee", "http://feed", ["air fryer"], fetch=lambda url: data)
        products = c.collect()
        self.assertEqual([p.external_id for p in products], ["1"])
        self.assertAlmostEqual(products[0].price, 299.9)

    def test_fetch_error_becomes_collector_error(self):
        def fetch(url):
            raise OSError("x")
        with self.assertRaises(CollectorError):
            GenericJsonCollector("shopee", "http://feed", [], fetch=fetch).collect()

    def test_matches_queries_accents(self):
        self.assertTrue(matches_queries("Cafeteira Elétrica", ["cafeteira"]))
        self.assertFalse(matches_queries("Cafeteira", ["notebook"]))
        self.assertTrue(matches_queries("Qualquer", []))


class ConfigTests(unittest.TestCase):
    def test_defaults_and_validation_no_channels(self):
        s = Settings.from_env({}, dotenv=None)
        errors = s.validate(dry_run=False)
        self.assertTrue(any("nenhum canal" in e for e in errors))
        self.assertEqual(s.validate(dry_run=True), [])

    def test_token_without_chat(self):
        s = Settings.from_env({"TELEGRAM_BOT_TOKEN": "1:a"}, dotenv=None)
        self.assertTrue(any("juntos" in e for e in s.validate(dry_run=True)))

    def test_poll_minimum(self):
        s = Settings.from_env({"POLL_MINUTES": "1"}, dotenv=None)
        self.assertTrue(any("POLL_MINUTES" in e for e in s.validate(dry_run=True)))

    def test_template_without_url_fails_validation(self):
        s = Settings.from_env({"AFFILIATE_TEMPLATE_SHOPEE": "https://s.shopee.com.br/FIXO"}, dotenv=None)
        self.assertTrue(any("{url}" in e for e in s.validate(dry_run=True)))

    def test_whatsapp_channel_names(self):
        s = Settings.from_env({
            "TELEGRAM_BOT_TOKEN": "1:a", "TELEGRAM_CHAT_ID": "-100",
            "WHATSAPP_ENABLED": "true", "WHATSAPP_API_URL": "http://localhost:8080/",
            "WHATSAPP_INSTANCE": "promo", "WHATSAPP_TARGETS": "a@g.us, b@g.us",
        }, dotenv=None)
        self.assertEqual(s.channel_names(), ["telegram", "whatsapp:a@g.us", "whatsapp:b@g.us"])
        self.assertEqual(s.whatsapp_api_url, "http://localhost:8080")

    def test_dotenv_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text('export A=1\nB="x y" # comentario\nC=\n# D=9\n', encoding="utf-8")
            env = {}
            load_dotenv(path, env)
            self.assertEqual(env, {"A": "1", "B": "x y", "C": ""})


if __name__ == "__main__":
    unittest.main()
