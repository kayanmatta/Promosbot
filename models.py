from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

from commercial import Availability, Coupon, Terms
from categories import LABELS, classify
from destinations import allowed_url


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Product:
    source: str
    external_id: str
    title: str
    url: str
    price: float
    original_price: float | None = None
    image_url: str | None = None
    currency: str = "BRL"
    note: str | None = None  # ex.: "Cupom: X"
    affiliate_url: str | None = None  # link já rastreado (ex.: deeplink da Awin)
    rating: float | None = None  # nota média (0 a 5), quando a fonte informa
    category: str | None = None  # categoria da fonte, usada para limitar variedade
    coupon: str | None = None  # código de cupom, quando a fonte informa de forma estruturada
    coupon_note: str | None = None  # condição do cupom (ex.: "valor mínimo R$ 100")
    price_context: str | None = None  # ex.: "23% abaixo da mediana de 30 dias" (preenchido pelo filtro histórico)
    fetched_at: datetime = field(default_factory=_utc_now)
    sold_count: int | None = None  # unidades vendidas, quando a fonte informa de forma exata
    retry_channels: tuple[str, ...] = ()  # backlog: somente falhas confirmadas

    recheck_after: datetime | None = None
    unavailable: bool = False
    source_category_id: str | None = None
    category_key: str | None = None
    identity: dict = field(default_factory=dict)
    promotion: Coupon | None = None
    terms: Terms | None = None
    seller: str | None = None
    commercial_error: bool = False
    availability: Availability | None = None
    cached: bool = field(default=False, compare=False)
    refresh_failed: bool = field(default=False, compare=False)

    rating_count: int | None = None
    seller_reputation_pct: float | None = None
    enrichment: dict = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self):
        if not isinstance(self.category_key, str) or self.category_key not in LABELS:
            self.category_key = classify(self.title, self.category)

    @property
    def commercial_family(self):
        from families import classify_family
        return classify_family(self.title, self.category)

    @property
    def discount_pct(self) -> float:
        if not self.original_price or self.original_price <= self.price:
            return 0.0
        # Arredonda para evitar erro de ponto flutuante: 80 de 100 daria 19.999... e cairia no mínimo de 20%.
        return round((1 - self.price / self.original_price) * 100, 6)

    @property
    def has_discount(self) -> bool:
        return self.discount_pct > 0

    @property
    def dedupe_key(self) -> str:
        return f"{self.source}:{self.external_id or self.url}"

    @property
    def score(self) -> float:
        """Ordenação das ofertas: desconto real somado a uma bonificação por nota alta e vendas.
        Heurística, não é medida de vendas. Nota abaixo de 4,5 reduz a pontuação."""
        value = self.discount_pct
        if self.rating is not None:
            value += (self.rating - 4.5) * 10
        if self.sold_count is not None:
            value += min(math.log10(self.sold_count + 1) * 20, 40)
        return value

    def is_valid(self) -> bool:
        return bool(not self.commercial_error and not self.unavailable and self.title and self.price > 0 and self.currency == "BRL"
                    and allowed_url(self.source, self.url)
                    and (not self.affiliate_url or allowed_url(self.source, self.affiliate_url, affiliate=True)))
