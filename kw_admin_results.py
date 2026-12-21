"""Read-only administrative projection of local planning snapshots."""
import sqlite3
from contextlib import closing
from pathlib import Path
from kw_plan_results import read_results


def snapshot(path, sources, limit=100):
    if not sources or not Path(path).is_file():
        return {'configured': False, 'items': [], 'publication': False}
    uri = Path(path).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
        try:
            rows = read_results(conn, sources, limit=limit)
        except sqlite3.OperationalError as exc:
            if 'no such table: kv' not in str(exc):
                raise
            rows = []
    return {'configured': True, 'items': [
        {k: row.get(k) for k in ('market', 'state', 'reasons', 'product_key', 'planned_at')}
        | {'publication': False} for row in rows], 'publication': False}
