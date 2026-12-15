import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import main
import telegram_lab as lab
from config import Settings
from models import Product
from storage import SeenStore


def item(i=1, title="SSD 500 GB", original=100, **kwargs):
    return Product("shopee", str(i), title, f"https://shopee.com.br/p/{i}", 50,
                   original_price=original, affiliate_url=f"https://shope.ee/test{i}",
                   rating=5, **kwargs)


class Preview(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(telegram_bot_token="fixture", telegram_chat_id="123456",
                                 shopee_feed_url="https://feed.invalid/data", send_interval_seconds=0)
        self.store = SeenStore(":memory:")
        self.addCleanup(self.store.close)
        output = redirect_stdout(io.StringIO())
        self.log = output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def preview(self, products, mode="promocoes", categories=()):
        return lab.prepare(main, self.store, products, self.settings, mode, categories)

    def test_limit_and_categories(self):
        self.settings.max_per_category_per_cycle = self.settings.max_posts_per_cycle = 20
        self.assertEqual(len(self.preview([item(i) for i in range(14)])), 10)
        self.assertFalse(self.preview([item()], categories={"games"}))
        self.assertEqual(len(self.preview([item()], categories={"hardware"})), 1)

    def test_discount_and_finds(self):
        find = item(title="Organizador modular para cozinha", original=None)
        self.assertFalse(self.preview([find]))
        self.assertEqual(len(self.preview([find], "achadinhos")), 1)
        self.assertEqual(len(self.preview([item(2), find], "hibrido")), 2)

    def test_duplicate_and_invalid(self):
        p = item(title="Organizador modular para cozinha")
        self.assertEqual(len(self.preview([p, p], "hibrido")), 1)
        self.assertFalse(self.preview([item(currency="USD"), item(2, unavailable=True)]))

    def test_preview_redacts_urls(self):
        self.settings.ranking_mode = "intelligent"
        self.assertEqual(len(self.preview([item()])), 1)
        self.assertNotIn("https://", self.log.getvalue())

    def test_unsafe_combination(self):
        with patch("argparse.ArgumentParser.error", side_effect=SystemExit), self.assertRaises(SystemExit):
            main.main(["--telegram-test", "--once"])
