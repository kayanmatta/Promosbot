"""Local planning snapshots, not publication approvals."""
import json
from hashlib import sha256


def save_results(conn, scope, results, now):
    if now.utcoffset() is None:
        raise ValueError('Timezone required')
    for candidate, plan in results:
        identity = [candidate['source_digest'], candidate['market'], candidate['received_url']]
        key = 'kw:plan:' + scope + ':' + sha256(json.dumps(identity).encode()).hexdigest()
        payload = json.dumps({'source_digest': identity[0], 'market': identity[1],
                              'state': plan.state, 'reasons': plan.reasons,
                              'product_key': plan.product_key, 'planned_at': now.isoformat(),
                              'publication': False})
        conn.execute('INSERT INTO kv(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, payload))


def read_results(conn, sources, *, limit=100):
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError('Invalid limit')
    scope = sha256(json.dumps(sorted(set(sources))).encode()).hexdigest()
    prefix = 'kw:plan:' + scope + ':'
    rows = conn.execute('SELECT value FROM kv WHERE key > ? AND key < ? ORDER BY key LIMIT ?',
                        (prefix, prefix + 'g', limit)).fetchall()
    results = []
    for (raw,) in rows:
        try:
            item = json.loads(raw)
            if not isinstance(item, dict) or item.get('publication') is not False:
                continue
            if not isinstance(item.get('state'), str):
                continue
            results.append(item)
        except (ValueError, TypeError):
            continue
    return results
