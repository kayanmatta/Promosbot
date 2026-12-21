"""Read-only triage. A shortlist is not authorization to publish."""
from dataclasses import dataclass
import re
from availability import availability
from commercial import eligibility
from product_quality import evaluate as quality
from kw_price_evidence import evaluate as prices
from kw_radar_resolution import resolve


@dataclass(frozen=True)
class Triage:
    state: str
    reasons: tuple[str, ...]


def triage(store, candidate, products, settings, now):
    products = tuple(products)
    result = resolve(candidate, products, now)
    if result.state != 'catalog_candidate':
        return Triage('review', (result.state,))
    p = result.product
    # Conservative title gate: even ambiguous older-console accessories need review.
    if re.search(r'\b(?:ps\s*[1-4]|play\s*station\s*(?:[1-4]|vita|portable)|psp)\b', p.title, re.I):
        return Triage('rejected', ('legacy_playstation',))
    try:
        q = quality(p, settings)
        if q.conflicts:
            return Triage('rejected', tuple(sorted(q.conflicts)))
        reasons = []
        if availability(p, settings, now) not in ('available', 'limited'):
            reasons.append('availability_unconfirmed')
        if p.promotion or p.coupon:
            reasons.append('coupon_' + eligibility(p, now))
        evidence = prices(store, candidate, products, now)
        if evidence.state != 'evidencia_favoravel':
            reasons.append(evidence.state)
        if 'rating' in q.negative:
            reasons.append('low_rating')
        if q.unknown:
            reasons.append('quality_evidence_incomplete')
        return Triage('review' if reasons else 'shortlist', tuple(reasons))
    except (ValueError, TypeError, AttributeError, ArithmeticError, LookupError):
        return Triage('review', ('evaluation_error',))
