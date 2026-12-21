"""Bounded, resumable planning scans; no delivery or approval side effects."""
import json
from hashlib import sha256
from kw_autopilot import plan
from kw_plan_results import save_results
from kw_radar_intake import RadarIntake


def scan(store, sources, products, settings, accounts, now, *, limit=50):
    sources = frozenset(sources)
    products = tuple(products)
    scope = sha256(json.dumps(sorted(sources)).encode()).hexdigest()
    key = 'kw:scan:' + scope
    row = store.conn.execute('SELECT value FROM kv WHERE key=?', (key,)).fetchone()
    after = row[0] if row else ''
    candidates, cursor = RadarIntake(store, sources).page(after=after, limit=limit)
    results = []
    for candidate in candidates:
        # Unexpected errors propagate: the cursor is not advanced on failure.
        result = plan(store, candidate, products, settings, accounts, now)
        results.append((candidate, result))
    # Checkpoint only after the entire page was evaluated. A new sweep starts
    # at the beginning, so newly inserted events and changed prices are revisited.
    with store.conn:
        save_results(store.conn, scope, results, now)
        store.conn.execute('INSERT INTO kv(key,value) VALUES (?,?) '
                           'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                           (key, cursor or ''))
    return results, cursor is None
