"""Offline registry of operator-imported official links. No network or session access.
An operator attestation is not proof of commission. Never infer identity from a short URL.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from destinations import allowed_url

@dataclass(frozen=True)
class LinkEvidence:
    source: str
    external_id: str
    original_url: str
    affiliate_url: str
    account: str
    observed_at: datetime
    expires_at: datetime
    evidence: str

    def valid(self, product, account, now):
        return (bool(account and self.evidence.strip()) and self.account == account
                and self.source == product.source and self.external_id == product.external_id
                and self.original_url == product.url
                and self.observed_at <= now < self.expires_at
                and allowed_url(self.source, self.original_url)
                and allowed_url(self.source, self.affiliate_url, affiliate=True)
                and self.affiliate_url != self.original_url)

class LinkRegistry:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def key(source, external_id, account):
        return 'kw:official-link:' + json.dumps([source, external_id, account], ensure_ascii=True)

    def put(self, evidence, product, account, now):
        if not evidence.valid(product, account, now):
            raise ValueError('Evidencia de link invalida ou expirada')
        self.put_many([(self.key(product.source, product.external_id, account), evidence)])

    @staticmethod
    def _serialize(evidence):
        data = vars(evidence).copy()
        for field in ('observed_at', 'expires_at'):
            data[field] = data[field].isoformat()
        return json.dumps(data)

    def put_many(self, entries):
        rows = [(key, self._serialize(evidence)) for key, evidence in entries]
        with self.store.conn:
            self.store.conn.executemany("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", rows)

    def lookup(self, product, account, now=None):
        now = now or datetime.now(timezone.utc)
        raw = self.store.get_kv(self.key(product.source, product.external_id, account))
        if not raw:
            return None
        try:
            data = json.loads(raw)
            for field in ('observed_at', 'expires_at'):
                data[field] = datetime.fromisoformat(data[field])
            evidence = LinkEvidence(**data)
            return evidence if evidence.valid(product, account, now) else None
        except (ValueError, TypeError, KeyError, AttributeError):
            return None
