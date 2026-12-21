"""Offline intake boundary for authorized promotional sources.
Only normalized URL candidates are persisted; never a chat transcript or sender.
No transport, network lookup, commercial approval or publication is performed.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from destinations import allowed_url


class RadarIntake:
    def __init__(self, store, authorized_sources):
        self.store = store
        self.authorized_sources = frozenset(authorized_sources)

    def ingest(self, source_id, message_id, text, observed_at, now=None):
        now = now or datetime.now(timezone.utc)
        if source_id not in self.authorized_sources:
            raise ValueError('Fonte nao autorizada')
        if not isinstance(message_id, str) or not 1 <= len(message_id) <= 256:
            raise ValueError('Identificador invalido')
        if not isinstance(text, str) or len(text) > 16000:
            raise ValueError('Mensagem invalida')
        if observed_at.utcoffset() is None or now.utcoffset() is None or observed_at > now:
            raise ValueError('Data invalida')
        candidates = {}
        for raw in re.findall(r'https://[^\s<>"\x00-\x1f]+', text):
            url = raw.rstrip('.,;!)]')
            if len(url) > 1200:
                continue
            for market in ('mercadolivre', 'shopee', 'amazon'):
                if allowed_url(market, url):
                    # A received URL may be another affiliate's link, never our own.
                    candidates[url] = {'market': market, 'received_url': url,
                                       'observed_at': observed_at.isoformat(),
                                       'state': 'unverified',
                                       'source_digest': sha256(source_id.encode()).hexdigest()}
                    break
        if len(candidates) > 20:
            raise ValueError('Muitas URLs na mensagem')
        if not candidates:
            return 0
        event = sha256(json.dumps([source_id, message_id]).encode()).hexdigest()
        key = 'kw:radar-intake:' + event
        payload = json.dumps(list(candidates.values()), ensure_ascii=True)
        with self.store.conn:
            cursor = self.store.conn.execute('INSERT OR IGNORE INTO kv (key,value) VALUES (?,?)', (key, payload))
        return len(candidates) if cursor.rowcount else 0

    def page(self, *, after='', limit=100):
        """Read a bounded page; revoked and legacy unattributed sources fail closed.

        Cursor refers to scanned events, not accepted candidates. No state changes.
        """
        prefix = 'kw:radar-intake:'
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Limite invalido')
        if after and not re.fullmatch(prefix + r'[0-9a-f]{64}', after):
            raise ValueError('Cursor invalido')
        allowed = {sha256(source.encode()).hexdigest() for source in self.authorized_sources}
        rows = self.store.conn.execute(
            'SELECT key,value FROM kv WHERE key > ? AND key < ? ORDER BY key LIMIT ?',
            (after or prefix, 'kw:radar-intake;', limit + 1)).fetchall()
        candidates = []
        for _, raw in rows[:limit]:
            try:
                items = json.loads(raw)
                if not isinstance(items, list) or len(items) > 20:
                    continue
                for item in items:
                    if (isinstance(item, dict) and item.get('source_digest') in allowed
                            and item.get('state') == 'unverified'
                            and item.get('market') in ('mercadolivre', 'shopee', 'amazon')
                            and allowed_url(item['market'], item.get('received_url'))):
                        candidates.append(item)
            except (ValueError, TypeError, KeyError):
                continue
        return candidates, rows[limit-1][0] if len(rows) > limit else None
