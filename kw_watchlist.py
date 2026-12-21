"""Anonymous commercial watch targets. No messaging or automatic approval."""
from dataclasses import dataclass, asdict
import json
import re
from datetime import datetime


@dataclass(frozen=True)
class WatchTarget:
    key: str
    category: str
    product_key: str
    ceiling_cents: int
    expires_at: datetime

    def validate(self):
        if (not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', self.key)
                or not self.category.strip() or not self.product_key.strip()
                or type(self.ceiling_cents) is not int or self.ceiling_cents <= 0
                or self.expires_at.utcoffset() is None):
            raise ValueError('Invalid watch target')


class Watchlist:
    def __init__(self, store):
        self.store = store

    def put(self, target, now):
        target.validate()
        if now.utcoffset() is None or target.expires_at <= now:
            raise ValueError('Expired target or invalid clock')
        with self.store.conn:
            self.store.conn.execute('INSERT INTO kv(key,value) VALUES (?,?) '
                'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                ('kw:watch:'+target.key, json.dumps({**asdict(target), 'expires_at':target.expires_at.isoformat()})))

    def matches(self, product_key, category, price_cents, now):
        if type(price_cents) is not int or price_cents <= 0 or now.utcoffset() is None:
            raise ValueError('Invalid observation')
        result = []
        for key, raw in self.store.conn.execute('SELECT key,value FROM kv WHERE key >= ? AND key < ? ORDER BY key', ('kw:watch:', 'kw:watch;')):
            data = json.loads(raw)
            data['expires_at'] = datetime.fromisoformat(data['expires_at'])
            target = WatchTarget(**data)
            target.validate()
            if key != 'kw:watch:'+target.key:
                raise ValueError('Corrupt target identity')
            if (target.expires_at > now and target.product_key == product_key
                    and target.category == category and price_cents <= target.ceiling_cents):
                result.append(target.key)
        return result
