"""Revalidação local imediatamente antes da reserva de uma entrega."""
from dataclasses import dataclass

from availability import availability, lifetime, publishable
from commercial import instant
from destinations import allowed_url
from pricing import Calculation, calculate


@dataclass(frozen=True)
class Review:
    status: str
    reason: str
    cost: Calculation | None = None
    direct_lookup: str = "unsupported"

    @property
    def allowed(self):
        return self.status in ("valid", "updated")


def review(product, settings, link, now, *, previous=None, failed=False):
    if failed or product.refresh_failed:
        return Review("temporary_failure", "source")
    if (not product.is_valid() or type(link.tracked) is not bool
            or settings.require_affiliate and not link.tracked
            or not allowed_url(product.source, link.url, affiliate=link.tracked)):
        return Review("invalid", "destination_or_product")
    return commercial_review(product, settings, now, previous=previous)


def commercial_review(product, settings, now, *, previous=None):
    if product.refresh_failed:
        return Review("temporary_failure", "source")
    state = availability(product, settings, now)
    if state in ("unavailable", "removed"):
        return Review("invalid", state)
    if product.recheck_after or not publishable(state, settings.availability_policy) or product.fetched_at > now:
        return Review("inconclusive", state)
    if previous and previous.fetched_at > product.fetched_at:
        return Review("inconclusive", "superseded")
    for data in (product.promotion, product.terms):
        if data and data.verified_at and not now - lifetime(product, settings) <= instant(data.verified_at) <= now:
            return Review("inconclusive", "old_verification")
    if product.terms and product.terms.included_coupon:
        return Review("inconclusive", "included_coupon")
    cost = calculate(product, now) if product.terms or product.promotion else None
    if product.promotion:
        if cost.status == "payment_required":
            mode = product.promotion.payment
            if (mode not in ("pix", "cash", "installment_total") or not cost.terms_verified
                    or getattr(product.terms, mode) is None):
                return Review("inconclusive", "payment")
            cost = calculate(product, now, payment=mode)
        if cost.status in ("expired", "invalid", "inactive"):
            return Review("invalid", cost.status)
        if cost.status in ("unknown", "reported"):
            return Review("inconclusive", cost.status)
    if previous and any(getattr(previous, field) != getattr(product, field) for field in (
            "price", "original_price", "promotion", "terms", "availability", "url", "affiliate_url", "seller")):
        return Review("updated", "latest", cost)
    return Review("valid", "cache" if product.cached else "observation", cost)
