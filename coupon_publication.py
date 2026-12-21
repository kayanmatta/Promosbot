"""Contrato de saída. Uma campanha de comissão não é evidência de aplicação."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from commercial import money


@dataclass(frozen=True)
class CouponPublication:
    origin: str
    scope: str
    item: str
    seller: str
    variant: str
    base: Decimal
    effective: Decimal
    verified_at: datetime
    applicable: bool
    conditions: tuple[str, ...]
    code: str | None = None
    redemption: str | None = None
    starts: datetime | None = None
    expires: datetime | None = None
    campaign: str | None = None
    region: str | None = None
    stackable: bool | None = None

    def matches(self, *, now, item, seller, variant, base, region=None):
        """Exige evidência específica já revalidada para a opção e o preço em BRL."""
        return (
            self.applicable is True and self.scope in {
                "platform", "store", "category", "campaign", "affiliate", "selected"
            }
            and all(isinstance(x,str) and x.strip() for x in
                    (self.origin, self.item, self.seller, self.variant, self.code or self.redemption))
            and (self.item,self.seller,self.variant) == (item,seller,variant)
            and (self.region is None or self.region == region)
            and self.verified_at <= now
            and (self.starts is None or self.starts <= self.verified_at)
            and (self.expires is None or now < self.expires)
            and money(base) == self.base and 0 < self.effective < self.base
            and self.effective == money(self.effective)
        )


def displayable_discount(product, cost):
    """Preços condicionados ao perfil do comprador não têm confirmação pública."""
    c = cost.coupon
    if not c or c != product.promotion or not cost.discount or not c.verified_at:
        return False
    if cost.status == "confirmed":
        return True
    # Modalidade explicitamente verificada, sem restrições pessoais ou de uso.
    return (cost.status == "conditional" and cost.terms_verified and bool(c.payment)
            and cost.payment == c.payment and c.stackable
            and not any((c.first_purchase, c.selected, c.uses, c.app, c.quantity > 1)))
