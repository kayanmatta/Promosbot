"""Memória de cálculo independente das séries de preços anunciados."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from commercial import Coupon, Terms, eligibility, instant, money, number


@dataclass(frozen=True)
class Calculation:
    source: str
    currency: str
    announced: Decimal
    reference: Decimal | None
    terms: Terms | None
    terms_verified: bool
    coupon: Coupon | None
    status: str
    payment: str | None
    quantity: int
    base: Decimal
    discount: Decimal
    subtotal: Decimal
    shipping: Decimal | None
    cashback: Decimal | None
    confirmed_total: Decimal | None
    conditional_total: Decimal | None
    conditional: bool


def calculate(product, now, *, payment=None, quantity=1, region=None):
    if (product.currency != "BRL" or product.commercial_error or type(quantity) is not int
            or not 1 <= quantity <= 1000000 or now.utcoffset() is None):
        raise ValueError("Condições inválidas")
    price = money(product.price)
    if price <= 0:
        raise ValueError("Preço não positivo")
    reference = money(product.original_price) if product.original_price is not None else None
    terms = product.terms
    verified = bool(terms and terms.verified_at and instant(terms.verified_at) <= now)
    unit = price
    if payment is not None:
        if payment not in ("cash", "pix", "installment_total") or not verified or getattr(terms, payment) is None:
            raise ValueError("Preço da modalidade não confirmado")
        unit = money(getattr(terms, payment))
    base = unit * quantity
    coupon = product.promotion
    status = eligibility(product, now, quantity=quantity, payment=payment, combined=payment is not None)
    if coupon and terms and terms.included_coupon:
        status = "included"
    if coupon and status in ("confirmed", "conditional"):
        if coupon.minimum is not None and base < money(coupon.minimum):
            status = "invalid"
        elif coupon.payment and not payment:
            status = "payment_required"
    discount = Decimal("0.00")
    if status in ("confirmed", "conditional"):
        raw = (base * number(coupon.percent) / 100 if coupon.percent is not None else number(coupon.fixed))
        discount = min(base, raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        if coupon.cap is not None:
            discount = min(discount, money(coupon.cap))
    subtotal = base - discount
    shipping = cashback = None
    if verified and quantity == 1:
        if terms.shipping is not None and (not terms.shipping_region or terms.shipping_region == region):
            shipping = money(terms.shipping)
        if terms.cashback is not None:
            cashback = money(terms.cashback)
    conditional = bool(payment or status == "conditional" or quantity > 1
                       or (terms and terms.shipping_region and shipping is not None))
    total = subtotal + shipping if shipping is not None else None
    return Calculation(product.source, product.currency, price, reference, terms, verified, coupon,
                       status, payment, quantity, base, discount, subtotal, shipping, cashback,
                       None if conditional else total, total if conditional else None, conditional)


def lowest_confirmed(entries):
    """Entradas equivalentes previamente validadas com estoque explícito."""
    costs = dict(entries)
    if len({cost.source for cost in costs.values()}) < 2 or any(
            cost.conditional or cost.confirmed_total is None for cost in costs.values()):
        return ()
    minimum = min(cost.confirmed_total for cost in costs.values())
    return tuple(sorted(k for k, cost in costs.items() if cost.confirmed_total == minimum))
