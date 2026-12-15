import sqlite3
import unittest
from unittest.mock import patch

from benchmark_sqlite import fixture, run
from storage import SeenStore


class BatchTests(unittest.TestCase):
    def test_chunked_commit_and_repeat(self):
        with SeenStore(":memory:") as db:
            statements = []
            db.conn.set_trace_callback(statements.append)
            self.assertEqual(db.record_prices(map(fixture, range(251))), 251)
            self.assertEqual(statements.count("COMMIT"), 2)
            self.assertEqual(db.record_prices([fixture(1)]), 0)
            self.assertEqual(db.conn.execute("SELECT count(*) FROM observations").fetchone()[0], 251)

    def test_schema5_pending_and_unknown(self):
        from datetime import timedelta
        from benchmark_sqlite import NOW
        from storage import SCHEMA_VERSION

        with SeenStore(":memory:") as db:
            product = fixture(1)
            db.stage([(product, ["a", "b"], NOW + timedelta(hours=1))], NOW)
            job = db.claim(product, "a", NOW)
            db.finish(job, "UNKNOWN", NOW)
            for table in ("observations", "match_keys", "listings", "canonical_products"):
                db.conn.execute(f"DROP TABLE {table}")
            db.conn.execute("PRAGMA user_version=5")
            sql = "SELECT * FROM delivery_queue ORDER BY id"
            before = db.conn.execute(sql).fetchall()
            db._migrate()
            self.assertEqual(db.conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(db.conn.execute(sql).fetchall(), before)
            self.assertIsNone(db.claim(product, "a", NOW))
            self.assertEqual(db.conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_rollback(self):
        with SeenStore(":memory:") as db:
            db.conn.execute("""CREATE TRIGGER fault BEFORE INSERT ON observations
                WHEN NEW.listing_id=2 BEGIN SELECT RAISE(ABORT,'fixture'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                db.record_prices([fixture(1), fixture(2)])
            for table in ("listings", "canonical_products", "observations", "price_history"):
                self.assertEqual(db.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    @patch("builtins.print")
    def test_benchmark_parity(self, _):
        counts = []
        for mode in ("single", "batch"):
            with SeenStore(":memory:") as db:
                stats = run(db, 100, mode, 30)
                self.assertIn("history", stats["plans"])
                counts.append([db.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                               for table in ("listings", "observations", "deliveries", "delivery_queue")])
        self.assertEqual(counts[0], counts[1])
