import json
import unittest
from datetime import datetime, timezone, timedelta
from storage import SeenStore
from kw_radar_intake import RadarIntake

class RadarIntakeTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(':memory:')
        self.addCleanup(self.store.close)
        self.radar = RadarIntake(self.store, ['allowed'])
        self.now = datetime.now(timezone.utc)

    def ingest(self, text, source='allowed', message='1', observed=None):
        return self.radar.ingest(source, message, text, observed or self.now, self.now)

    def test_authorized_and_idempotent(self):
        self.assertEqual(self.ingest('Oferta https://meli.la/example https://meli.la/example'), 1)
        self.assertEqual(self.ingest('https://meli.la/changed'), 0)

    def test_unauthorized(self):
        with self.assertRaises(ValueError):
            self.ingest('https://meli.la/example', source='unknown')

    def test_no_transcript_or_affiliate_claim(self):
        self.assertEqual(self.ingest('private text https://meli.la/example https://shope.ee/example https://evil.example/x'), 2)
        raw = self.store.conn.execute("SELECT value FROM kv WHERE key LIKE 'kw:radar-intake:%'").fetchone()[0]
        self.assertNotIn('private text', raw)
        self.assertTrue(all(x['state']=='unverified' and 'affiliate_url' not in x for x in json.loads(raw)))

    def test_bad_urls(self):
        self.assertEqual(self.ingest('https://meli.la.evil.example/x https://user@meli.la/x https://kabum.com.br/x'), 0)

    def test_future_timestamp(self):
        with self.assertRaises(ValueError):
            self.ingest('https://meli.la/example', observed=self.now+timedelta(seconds=1))

    def test_batch_limit(self):
        with self.assertRaises(ValueError):
            self.ingest(' '.join('https://meli.la/'+str(i) for i in range(21)))

    def test_page_revoked_source(self):
        self.ingest('https://meli.la/example')
        self.assertEqual(len(self.radar.page()[0]), 1)
        self.assertEqual(RadarIntake(self.store, []).page(), ([], None))

    def test_page_cursor(self):
        for i in range(3):
            self.ingest('https://meli.la/'+str(i), message=str(i))
        cursor = ''
        urls = []
        while cursor is not None:
            items, cursor = self.radar.page(after=cursor, limit=1)
            urls.extend(x['received_url'] for x in items)
        self.assertEqual(len(set(urls)), 3)

    def test_page_legacy_and_corrupt(self):
        self.store.set_kv('kw:radar-intake:'+'a'*64, '[{"state":"unverified"}]')
        self.store.set_kv('kw:radar-intake:'+'b'*64, 'invalid json')
        self.assertEqual(self.radar.page(), ([], None))

    def test_page_invalid_limits(self):
        for limit in (0, 501, True):
            with self.assertRaises(ValueError):
                self.radar.page(limit=limit)
        with self.assertRaises(ValueError):
            self.radar.page(after='invalid')
