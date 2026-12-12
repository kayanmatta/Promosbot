from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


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
    fetched_at: datetime = field(default_factory=_utc_now)

    @property
    def discount_pct(self) -> float:
        if not self.original_price or self.original_price <= self.price:
            return 0.0
        return (1 - self.price / self.original_price) * 100

    @property
    def has_discount(self) -> bool:
        return self.discount_pct > 0

    @property
    def dedupe_key(self) -> str:
        return f"{self.source}:{self.external_id or self.url}"

    @property
    def score(self) -> float:
        """Ordenação das ofertas: desconto real somado a uma bonificação por nota alta.
        Heurística, não é medida de vendas. Nota abaixo de 4,5 reduz a pontuação."""
        value = self.discount_pct
        if self.rating is not None:
            value += (self.rating - 4.5) * 10
        return value

    def is_valid(self) -> bool:
        return bool(self.title and self.url.startswith("http") and self.price > 0)
