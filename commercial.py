"""Contrato local para dados estruturados recebidos de uma fonte autorizada."""
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP


def instant(value):
    if not isinstance(value, str):
        raise ValueError("Data inválida")
    stamp = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
    if stamp.utcoffset() is None:
        raise ValueError("Fuso ausente")
    return stamp


def number(value):
    if type(value) not in (str, int, float, Decimal) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,8})?", str(value)):
        raise ValueError("Valor inválido")
    return Decimal(str(value))


def money(value):
    return number(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def label(value):
    if not isinstance(value, str) or not re.fullmatch(r"[\w +.,&-]{1,80}", value) or not value.strip():
        raise ValueError("Identificador comercial inválido")
    return value


@dataclass(frozen=True)
class Coupon:
    code: str
    source: str
    origin: str
    percent: str | None = None
    fixed: str | None = None
    minimum: str | None = None
    cap: str | None = None
    starts: str | None = None
    expires: str | None = None
    verified_at: str | None = None
    products: tuple = ()
    categories: tuple = ()
    seller: str | None = None
    first_purchase: bool = False
    selected: bool = False
    app: bool = False
    payment: str | None = None
    quantity: int = 1
    uses: int | None = None
    stackable: bool = False
    applies_to_advertised: bool | None = None

    def __post_init__(self):
        for value in (self.code, self.source, self.origin):
            label(value)
        for name in ("products", "categories"):
            values = getattr(self, name)
            if not isinstance(values, (tuple, list)) or len(values) > 100:
                raise ValueError(name)
            object.__setattr__(self, name, tuple(label(x) for x in values))
        for text in (self.seller, self.payment):
            if text is not None:
                label(text)
        for flag in (self.first_purchase, self.selected, self.app, self.stackable):
            if type(flag) is not bool:
                raise ValueError("Condição inválida")
        if self.applies_to_advertised is not None and type(self.applies_to_advertised) is not bool:
            raise ValueError("Base inválida")
        for value in (self.quantity, self.uses if self.uses is not None else 1):
            if type(value) is not int or not 1 <= value <= 1000000:
                raise ValueError("Limite inválido")
        for value in (self.starts, self.expires, self.verified_at):
            if value is not None:
                instant(value)
        for value in (self.minimum, self.cap, self.fixed, self.percent):
            if value is not None:
                number(value)


def eligibility(product, now, *, quantity=1, payment=None, combined=False):
    c = product.promotion
    if not c:
        return "reported" if product.coupon else "absent"
    if (c.source != product.source or product.currency != "BRL"
            or (c.percent is not None and c.fixed is not None)
            or (c.percent is not None and not 0 < number(c.percent) <= 100)
            or (c.fixed is not None and not money(c.fixed)) or (c.cap is not None and not money(c.cap))
            or (c.starts and c.expires and instant(c.starts) >= instant(c.expires))
            or (c.products and product.external_id not in c.products)
            or (c.seller and product.seller and c.seller != product.seller)
            or (c.payment and payment and c.payment != payment)
            or (combined and not c.stackable) or c.applies_to_advertised is False):
        return "invalid"
    if c.expires and now >= instant(c.expires):
        return "expired"
    if c.starts and now < instant(c.starts):
        return "inactive"
    if not c.verified_at:
        return "reported"
    if (instant(c.verified_at) > now or c.applies_to_advertised is None
            or (c.categories and product.category_key == "other")
            or (c.seller and not product.seller) or (c.fixed is None and c.percent is None)):
        return "unknown"
    if (c.categories and product.category_key not in c.categories) or quantity < c.quantity:
        return "invalid"
    if c.minimum is not None and money(product.price) * quantity < money(c.minimum):
        return "invalid"
    if any((c.first_purchase, c.selected, c.app, c.payment, c.uses, c.quantity > 1)):
        return "conditional"
    return "confirmed"


@dataclass(frozen=True)
class Terms:
    origin: str
    verified_at: str | None = None
    cash: str | None = None
    pix: str | None = None
    installment_total: str | None = None
    shipping: str | None = None
    cashback: str | None = None
    shipping_region: str | None = None
    included_coupon: bool = False

    def __post_init__(self):
        label(self.origin)
        if self.verified_at is not None:
            instant(self.verified_at)
        if self.shipping_region is not None:
            label(self.shipping_region)
        if type(self.included_coupon) is not bool:
            raise ValueError("Cupom incluído inválido")
        for field in ("cash", "pix", "installment_total", "shipping", "cashback"):
            value = getattr(self, field)
            if value is not None and not money(value) and field not in ("shipping", "cashback"):
                raise ValueError("Preço inválido")


@dataclass(frozen=True)
class Availability:
    state: str
    origin: str
    checked_at: str | None = None
    expires: str | None = None
    variant: str | None = None
    region: str | None = None
    confidence: str = "reported"

    def __post_init__(self):
        if self.state not in ("available", "unavailable", "limited", "presale", "unknown", "removed", "stale"):
            raise ValueError("Disponibilidade inválida")
        if self.confidence not in ("reported", "verified", "unknown"):
            raise ValueError("Confiança inválida")
        label(self.origin)
        for text in (self.variant, self.region):
            if text is not None:
                label(text)
        for stamp in (self.checked_at, self.expires):
            if stamp is not None:
                instant(stamp)


def attach(product, item):
    """Um erro de contrato não deve liberar um preço anterior da fila."""
    try:
        if item.get("availability") is not None:
            product.availability = Availability(**item["availability"])
        if item.get("terms") is not None:
            product.terms = Terms(**item["terms"])
        if item.get("seller") is not None:
            product.seller = label(item["seller"])
        if item.get("promotion") is not None:
            product.promotion = Coupon(**item["promotion"])
    except (ValueError, TypeError):
        product.commercial_error = True
