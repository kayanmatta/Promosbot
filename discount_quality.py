"""Indicadores para revisão humana. Sem efeitos na fila ou no ranking."""
import math
from dataclasses import dataclass
from datetime import timedelta
from statistics import median

from price_analysis import History


@dataclass(frozen=True)
class Thresholds:
    inflated: float = 40
    spike: float = 25
    recent_days: int = 3
    advertised: float = 30
    near: float = 5
    divergence: float = 35
    favorable: float = 10

    def __post_init__(self):
        if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0
               for v in vars(self).values()) or not self.near < self.favorable <= 100:
            raise ValueError("Limiares inválidos")


@dataclass(frozen=True)
class Assessment:
    status: str
    advertised_pct: float | None
    historical_pct: float | None
    reference: float | None
    count: int
    days: int
    coverage: float
    confidence: str
    reasons: dict[str, str]


def assess(product, history: History, limits=Thresholds()):
    reasons = {}
    price, original = product.price, product.original_price
    ref = history.median
    announced = historical = None

    def result(status, confidence="baixa"):
        return Assessment(status, announced, historical, ref, history.count, history.days,
                          history.coverage, confidence, reasons)

    def positive(value):
        return type(value) in (int, float) and math.isfinite(value) and value > 0

    if (not positive(price) or product.currency != history.currency or
            (original is not None and (not positive(original) or original < price)) or
            (history.latest_at and history.latest_at >= product.fetched_at)):
        reasons["invalid"] = "Confira preços, moeda e data de corte do histórico."
        return result("dados_inconsistentes")
    if original is not None:
        announced = product.discount_pct
    if ref:
        historical = 100 * (1 - price / ref)
    if not history.sufficient or not ref:
        reasons["sample"] = "Poucas datas observadas para confirmar o desconto."
        return result("historico_insuficiente")

    if original and 100 * (original / ref - 1) >= limits.inflated - 1e-8:
        reasons["inflated"] = "O preço original informado supera muito a mediana."
    if announced and announced >= limits.advertised and abs(historical) <= limits.near + 1e-8:
        reasons["near"] = "Apesar do desconto anunciado, o preço está perto da mediana."
    if historical < 0:
        reasons["above"] = "O preço final supera a mediana."
    if (len(history.daily) >= 3 and history.latest_at >= product.fetched_at - timedelta(days=limits.recent_days)
            and announced and price < history.latest):
        previous = median([p for _, p in history.daily[:-1]])
        if 100 * (history.latest / previous - 1) >= limits.spike - 1e-8:
            reasons["spike"] = "O último preço subiu antes da redução anunciada."
    if history.spreads and median(history.spreads) >= limits.divergence - 1e-8:
        reasons["sources"] = "As fontes divergem em datas comparáveis. Revise a equivalência."
        return result("dados_inconsistentes")
    confidence = "alta" if history.coverage >= 0.5 and history.days >= 7 else "moderada"
    if {"near", "inflated", "spike"} & reasons.keys() or ("above" in reasons and announced):
        return result("possivel_desconto_artificial", confidence)
    if historical >= limits.favorable - 1e-8:
        reasons["below"] = "O preço está abaixo da mediana pelo mínimo configurado."
        return result("evidencia_favoravel", confidence)
    if not reasons:
        reasons["regular"] = "O preço está na faixa habitual."
    return result("desconto_comum", confidence)
