import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backup_admin import InstanceLock, backup, copy_database, restore
from storage import SeenStore


class Backup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name).resolve() / "test.db"
        self.folder = self.db.parent / "out"
        with SeenStore(str(self.db)) as store:
            self.assertEqual(store.conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            store.set_kv("test", "before")
            self.archive = backup(self.db, self.folder)
            store.set_kv("test", "after")

    def read(self):
        with SeenStore(str(self.db)) as store:
            return store.get_kv("test")

    def test_wal_and_reversal(self):
        previous = restore(self.db, self.archive, self.folder, "RESTORE")
        self.assertEqual(self.read(), "before")
        restore(self.db, previous, self.folder, "RESTORE")
        self.assertEqual(self.read(), "after")

    def test_retention(self):
        unrelated = self.folder / "other.sqlite"
        unrelated.touch()
        latest = backup(self.db, self.folder, 1)
        self.assertEqual(set(self.folder.glob('*.sqlite')), {latest, unrelated})
        with self.assertRaises(ValueError):
            backup(self.db, self.folder, 0)

    def test_clock_ties_and_rollback(self):
        stamp = int(self.archive.name.split("-")[2])
        with patch("backup_admin.time.time_ns", side_effect=[stamp, stamp-1]), patch("backup_admin.uuid4") as uid:
            uid.return_value.hex = "f"*32
            first = backup(self.db, self.folder, 2)
            uid.return_value.hex = "0"*32
            second = backup(self.db, self.folder, 1)
        self.assertGreater(second.name, first.name)
        self.assertEqual(list(self.folder.glob("*.sqlite")), [second])

    def test_concurrent_writer(self):
        lock = InstanceLock(next(self.folder.glob("*.lock")))
        self.assertTrue(lock.acquire())
        self.addCleanup(lock.release)
        with self.assertRaises(RuntimeError):
            backup(self.db, self.folder, 1)
        self.assertTrue(self.archive.exists())

    def test_active(self):
        lock = InstanceLock(str(self.db) + ".lock")
        self.assertTrue(lock.acquire())
        self.addCleanup(lock.release)
        with self.assertRaises(RuntimeError):
            restore(self.db, self.archive, self.folder, "RESTORE")

    def test_invalid(self):
        self.archive.write_bytes(b"bad")
        with self.assertRaises(sqlite3.DatabaseError):
            restore(self.db, self.archive, self.folder, "RESTORE")
        self.assertEqual(self.read(), "after")

    def test_version(self):
        conn = sqlite3.connect(self.archive)
        conn.execute("PRAGMA user_version=4")
        conn.close()
        with self.assertRaises(ValueError):
            restore(self.db, self.archive, self.folder, "RESTORE")

    def test_failure(self):
        def fail(src, dest):
            if list(self.folder.glob("previous-*")):
                raise OSError()
            copy_database(src, dest)

        with patch("backup_admin.copy_database", fail), self.assertRaises(OSError):
            restore(self.db, self.archive, self.folder, "RESTORE")
        self.assertEqual(self.read(), "after")
        self.assertEqual(len(list(self.folder.glob("previous-*"))), 1)

    def reject_changed_archive(self, statements):
        import contextlib
        with contextlib.closing(sqlite3.connect(self.archive)) as conn:
            conn.executescript(statements)
        with self.assertRaises(ValueError):
            restore(self.db, self.archive, self.folder, "RESTORE")
        self.assertEqual(self.read(), "after")
        self.assertFalse(list(self.folder.glob("previous-*")))

    def test_unexpected_trigger(self):
        self.reject_changed_archive("CREATE TRIGGER extra AFTER INSERT ON deliveries BEGIN SELECT 1; END")

    def test_unexpected_view(self):
        self.reject_changed_archive("CREATE VIEW extra AS SELECT 1")

    def test_incorrect_unique_key(self):
        self.reject_changed_archive("DROP INDEX queue_active; CREATE UNIQUE INDEX queue_active ON delivery_queue(id)")

    def test_incorrect_predicate(self):
        self.reject_changed_archive("""DROP INDEX queue_active;
            CREATE UNIQUE INDEX queue_active ON delivery_queue(dedupe_key,channel) WHERE state='PENDING'""")

    def test_orphan(self):
        self.reject_changed_archive("""PRAGMA foreign_keys=OFF;
            INSERT INTO observations VALUES (123,'BRL','2026-01-01',10,NULL)""")
