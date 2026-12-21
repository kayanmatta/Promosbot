"""Read-only price evidence for Radar candidates; never authorizes publication."""
from dataclasses import dataclass
from datetime import timedelta
from math import isfinite
import identity
from discount_quality import assess
from kw_radar_resolution import resolve


@dataclass(frozen=True)
class PriceEvidence:
    state: str
    windows: tuple = ()
    assessment: object = None


def evaluate(store, candidate, products, now, *, max_age=timedelta(minutes=30), min_days=5):
    if type(min_days) is not int or min_days < 5:
        raise ValueError('Minimum five distinct observation days required')
    result = resolve(candidate, products, now, max_age)
    if result.state != 'catalog_candidate':
        return PriceEvidence(result.state)
    p = result.product
    if (p.currency != 'BRL' or p.unavailable or p.commercial_error or p.recheck_after
            or p.promotion or p.coupon or (p.terms and p.terms.included_coupon)
            or type(p.price) not in (int, float) or not isfinite(p.price) or p.price <= 0):
        return PriceEvidence('incompatible_price')
    lookup, _ = identity.key(p)
    row = store.conn.execute('SELECT id FROM listings WHERE source=? AND external_id=? AND fingerprint=?', lookup).fetchone()
    if row is None:
        return PriceEvidence('history_missing')
    windows = tuple(store.history(listing_id=row[0], before=p.fetched_at, days=days,
                                  min_days=min_days, current=p.price) for days in (7, 30, 90, 180))
    assessment = assess(p, windows[1])
    return PriceEvidence(assessment.status, windows, assessment)
