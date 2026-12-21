"""Read-only supervised planning. Never sends or reserves a delivery."""
from dataclasses import dataclass
from affiliate import Link
from kw_link_registry import LinkRegistry
from kw_radar_curation import triage
from kw_radar_resolution import resolve
from revalidation import review


@dataclass(frozen=True)
class Plan:
    state: str
    reasons: tuple[str, ...] = ()
    product_key: str | None = None


def plan(store, candidate, products, settings, accounts, now):
    products = tuple(products)
    decision = triage(store, candidate, products, settings, now)
    if decision.state != 'shortlist':
        return Plan(decision.state, decision.reasons)
    resolved = resolve(candidate, products, now)
    if resolved.state != 'catalog_candidate':
        return Plan('review', (resolved.state,))
    product = resolved.product
    account = accounts.get(product.source)
    evidence = LinkRegistry(store).lookup(product, account, now) if account else None
    if evidence is None:
        return Plan('awaiting_link', ('official_link_missing',), product.dedupe_key)
    check = review(product, settings, Link(evidence.affiliate_url, True), now)
    if not check.allowed:
        return Plan('review', (check.reason,), product.dedupe_key)
    return Plan('awaiting_approval', ('live_revalidation_required',), product.dedupe_key)
