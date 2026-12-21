"""Offline bridge from received URLs to independently collected catalog products.
Never resolve redirects, infer affiliate ownership or approve publication here.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from urllib.parse import urlsplit
from destinations import allowed_url
from models import Product


@dataclass(frozen=True)
class Resolution:
    state: str
    product: Product | None = None


def _key(market, url):
    if market not in ('mercadolivre', 'shopee', 'amazon') or not allowed_url(market, url):
        return None
    parts = urlsplit(url)
    # Short links and query-dependent destinations require an authorized resolver.
    if parts.hostname in ('meli.la', 'shope.ee', 'amzn.to', 'amzn.asia'):
        return None
    if not parts.path or parts.path == '/':
        return None
    return market, parts.hostname, parts.path, parts.query, parts.fragment


def resolve(candidate, products, now, max_age=timedelta(minutes=30)):
    if now.utcoffset() is None or max_age <= timedelta(0):
        raise ValueError('Invalid clock or freshness policy')
    try:
        observed = datetime.fromisoformat(candidate['observed_at'])
        key = _key(candidate['market'], candidate['received_url'])
        if observed.utcoffset() is None or observed > now or candidate['state'] != 'unverified':
            return Resolution('invalid')
    except (KeyError, ValueError, TypeError, AttributeError):
        return Resolution('invalid')
    if now - observed > max_age:
        return Resolution('stale_signal')
    if key is None:
        return Resolution('requires_resolution')
    matches = [p for p in products if _key(p.source, p.url) == key]
    if not matches:
        return Resolution('not_found')
    if len(matches) != 1:
        return Resolution('ambiguous')
    p = matches[0]
    if (not p.is_valid() or not isfinite(p.price) or p.cached or p.refresh_failed or p.fetched_at.utcoffset() is None
            or not now - max_age <= p.fetched_at <= now):
        return Resolution('requires_refresh')
    return Resolution('catalog_candidate', p)
