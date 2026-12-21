"""Semântica compartilhada de demanda. Sem inferência de período ou vendas."""
import math
import re
from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class Count:
    value: int | None = None
    precision: str = "desconhecido"

    @property
    def exact(self):
        return self.value if self.precision == "exato" else None


def counter(raw):
    if type(raw) not in (int, str):
        return Count()
    text = str(raw).strip().casefold()
    if re.fullmatch(r"[0-9]{1,15}", text):
        return Count(int(text), "exato")
    match = re.fullmatch(
        r"(mais de |>|~|cerca de |aprox\.? )? *([0-9]{1,9}(?:,[0-9]{1,3})?)"
        r" *(milhão|milhões|mil|k|mi)? *(\+)?(?: vendidos?)?", text)
    if not match:
        return Count()
    prefix, number, unit, plus = match.groups()
    amount = Decimal(number.replace(",", ".")) * (
        1000 if unit in ("mil", "k") else 1000000 if unit else 1)
    if not unit and "," in number or amount != int(amount):
        return Count()
    lower = prefix in ("mais de ", ">") or plus
    return Count(int(amount), "limite_inferior" if lower else "aproximado")


@dataclass(frozen=True)
class Demand:
    product_sales: Count = Count()
    review_count: Count = Count()
    rating: float | None = None
    rank: int | None = None
    rank_category: str | None = None
    seller_sales: Count = Count()
    followers: Count = Count()
    reputation: str | None = None
    interest: float | None = None
    growth: float | None = None


def popularity(source, sales, cohort=()):
    """Volume Shopee. Para as demais fontes, posição só na mesma categoria e fonte."""
    n = sales.exact
    if n is None:
        return None
    if source == "shopee":
        return min(100, round(20 * math.log10(1 + n), 2))
    if len(cohort) > 1 and cohort[0] != cohort[-1]:
        return 100 * bisect_left(cohort, n) / (len(cohort) - 1)
    return None


@dataclass(frozen=True)
class Observation:
    marketplace: str
    listing: str
    seller: str
    variant: str
    series: str
    at: datetime
    sales: Count
    cumulative_authorized: bool = False


def daily_velocity(first, last):
    """Média no intervalo observado, apenas para contador cumulativo autorizado."""
    if not first or not last:
        return None
    for field in ("marketplace", "listing", "seller", "variant", "series"):
        if not getattr(first, field) or getattr(first, field) != getattr(last, field):
            return None
    if not all(o.at.tzinfo and o.cumulative_authorized and o.sales.exact is not None for o in (first, last)):
        return None
    seconds = last.at.timestamp() - first.at.timestamp()
    delta = last.sales.exact - first.sales.exact
    return delta * 86400 / seconds if seconds > 0 and delta >= 0 else None
