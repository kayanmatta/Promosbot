import unittest

from config import Settings
from shopee_sources import Sources


class Configuration(unittest.TestCase):
    def test_legacy(self):
        s = Settings.from_env({"SHOPEE_FEED_URL": "https://example.org/a"}, dotenv=None)
        self.assertTrue(s.shopee_enabled)
        self.assertFalse(s.shopee_sources.configured)

    def test_parts(self):
        s = Settings.from_env({"SHOPEE_FEEDS": """[
          {"id":"br","url":"https://example.org/a"},
          {"id":"off","url":"https://example.org/b","enabled":false},
          {"id":"oficial","parts":["https://example.org/c","https://example.org/d?secret"],"priority":1,"refresh_minutes":60}
        ]"""}, dotenv=None)
        self.assertEqual([p.key for p in s.shopee_sources.parts], ["oficial.1", "oficial.2", "br.1"])
        self.assertNotIn("secret", repr(s.shopee_sources))
        self.assertIn("https://example.org/d?secret", s.secrets())

    def test_invalid(self):
        for raw in ('{}', '[{"id":"br","url":"http://example.org/secret"}]',
                    '[{"id":"br","url":"https://user:secret@example.org/a"}]',
                    '[{"id":"br","parts":[]}]', 'secret'):
            with self.assertRaisesRegex(ValueError, "SHOPEE_FEEDS") as e:
                Sources.parse({"SHOPEE_FEEDS": raw})
            self.assertNotIn("secret", str(e.exception))
        with self.assertRaises(ValueError):
            Sources.parse({"SHOPEE_MULTI_TOTAL_ROWS":"500001"})
