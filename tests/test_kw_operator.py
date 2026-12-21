import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from config import Settings
from storage import SeenStore
from kw_operator import run
from main import main


class OperatorTests(unittest.TestCase):
    def test_missing_database(self):
        with tempfile.TemporaryDirectory() as root:
            lock = Mock()
            self.assertEqual(run(Settings(db_path=str(Path(root)/'missing.db')), lock,
                                 {'KW_RADAR_SOURCES':'a'}), 2)
            lock.assert_not_called()

    def test_local_scan(self):
        with tempfile.TemporaryDirectory() as root:
            path = str(Path(root)/'test.db')
            with SeenStore(path):
                pass
            lock = Mock()
            with patch('kw_operator.scan', return_value=([], True)) as scan:
                self.assertEqual(run(Settings(db_path=path), lock, {'KW_RADAR_SOURCES':'a'}), 0)
                scan.assert_called_once()
            lock.return_value.release.assert_called_once()

    def test_exclusive_cli(self):
        with self.assertRaises(SystemExit):
            main(['--kw-plan', '--demo'])
