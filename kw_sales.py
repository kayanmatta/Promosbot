"""Offline reconciliation of operator-imported marketplace commission reports.
Amounts are BRL cents; no click or estimated commission is treated as a sale.
"""
from dataclasses import dataclass, asdict
from datetime import datetime
import json


@dataclass(frozen=True)
class Commission:
    source: str
    account: str
    transaction: str
    category: str
    status: str
    cents: int
    observed_at: datetime
    evidence: str

    def validate(self):
        if (self.source not in {'mercadolivre', 'shopee', 'amazon'}
                or not all(isinstance(v, str) and v.strip() for v in
                           (self.account, self.transaction, self.category, self.evidence))
                or self.status not in {'pending', 'approved', 'paid', 'cancelled'}
                or type(self.cents) is not int or self.cents < 0
                or not isinstance(self.observed_at, datetime)
                or self.observed_at.utcoffset() is None):
            raise ValueError('Invalid commission report')

    def key(self):
        return 'kw:commission:' + json.dumps([self.source, self.account, self.transaction])

    def encode(self):
        return json.dumps({**asdict(self), 'observed_at': self.observed_at.isoformat()}, sort_keys=True)

    @classmethod
    def decode(cls, raw):
        data = json.loads(raw)
        data['observed_at'] = datetime.fromisoformat(data['observed_at'])
        row = cls(**data)
        row.validate()
        return row


class SalesLedger:
    def __init__(self, store):
        self.store = store

    def import_report(self, rows, source, account, now):
        if now.utcoffset() is None:
            raise ValueError('Timezone required')
        rows = list(rows)
        if len(rows) > 1000:
            raise ValueError('Batch too large')
        seen = set()
        conn = self.store.conn
        if conn.in_transaction:
            raise RuntimeError('Import requires independent transaction')
        conn.execute('BEGIN IMMEDIATE')
        try:
            for row in rows:
                row.validate()
                key = row.key()
                if (row.source != source or row.account != account or key in seen
                        or row.observed_at > now):
                    raise ValueError('Invalid report scope, date or duplicate')
                seen.add(key)
                old = conn.execute('SELECT value FROM kv WHERE key=?', (key,)).fetchone()
                if old:
                    previous = Commission.decode(old[0])
                    if row.observed_at < previous.observed_at:
                        raise ValueError('Stale report')
                    if row.observed_at == previous.observed_at and row != previous:
                        raise ValueError('Conflicting report')
                    if row == previous:
                        continue
                conn.execute('INSERT OR REPLACE INTO kv(key,value) VALUES (?,?)', (key,row.encode()))
            conn.commit()
        except BaseException:
            conn.rollback()
            raise

    def totals(self, source, account):
        result = {}
        prefix = 'kw:commission:'
        for key, raw in self.store.conn.execute('SELECT key,value FROM kv WHERE key >= ? AND key < ?',
                                                (prefix, 'kw:commission;')):
            row = Commission.decode(raw)
            if row.key() != key:
                raise ValueError('Corrupt commission identity')
            if (row.source, row.account) != (source, account):
                continue
            totals = result.setdefault(row.category, {s: 0 for s in ('pending','approved','paid','cancelled')})
            totals[row.status] += row.cents
        return result
