import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from storage import SeenStore
from kw_autopilot import Plan
from kw_plan_results import save_results
from kw_admin_results import snapshot
from hashlib import sha256
import json


class AdminProjectionTests(unittest.TestCase):
    def test_missing_does_not_create(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'missing.db'
            self.assertFalse(snapshot(path, ['a'])['configured'])
            self.assertFalse(path.exists())

    def test_scope_and_projection(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'test.db'
            with SeenStore(str(path)) as store:
                scope = sha256(json.dumps(['a']).encode()).hexdigest()
                save_results(store.conn, scope, [({'source_digest':'secret', 'market':'shopee', 'received_url':'https://example.com'}, Plan('review'))], datetime.now(timezone.utc))
                store.conn.commit()
            result = snapshot(path, ['a'])
            self.assertEqual(result['items'][0]['state'], 'review')
            self.assertNotIn('source_digest', result['items'][0])
            self.assertFalse(result['items'][0]['publication'])
            self.assertEqual(snapshot(path, ['b'])['items'], [])
