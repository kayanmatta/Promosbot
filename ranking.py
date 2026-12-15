"""Heurísticas locais. Nenhuma decisão de elegibilidade ou entrega."""
import math
from dataclasses import dataclass

from availability import expires_at, lifetime
from discount_quality import assess


def weights(raw):
    values = tuple(float(x) for x in raw.split(","))
    if (len(values) != 6 or any(not 0 <= x <= 100 for x in values)
            or not math.isclose(sum(values), 100, rel_tol=0, abs_tol=1e-8)):
        raise ValueError("Pesos inválidos")
    return values


def bound(x):
    return max(0, min(100, x))


@dataclass(frozen=True)
class Score:
    total: float
    dimensions: dict
    reasons: tuple


def score(p, history, cost, stock, settings, now, *, comparison=None, popularity=None):
    quality = assess(p, history)
    reasons = [quality.status, stock, cost.status]
    historical = saving = None
    if quality.status in ("possivel_desconto_artificial", "dados_inconsistentes"):
        historical = saving = 0
    elif history.sufficient and history.median:
        historical = bound(100 * history.minimum / p.price) * min(1, history.coverage * 2)
        paid = p.price if cost.conditional else float(cost.subtotal)
        saving = bound(300 * (1 - paid / history.median))
    elif p.has_discount:
        reasons.append("apenas_anunciado")
        saving = min(20, p.discount_pct / 2)

    commercial = {"available": 65, "limited": 65, "unknown": 25}.get(stock, 0)
    if cost.confirmed_total is not None:
        commercial += 35
    if cost.conditional or p.promotion and cost.status != "confirmed":
        commercial = min(commercial, 35)
    signals = []
    if p.rating is not None and 0 <= p.rating <= 5:
        count = p.rating_count
        strength = min(1, math.log10(1 + count) / 2) if type(count) is int and count >= 0 else 0.25
        signals.append(20 + (20 * p.rating - 20) * strength)
    if popularity is not None:
        signals.append(bound(popularity))
    if type(p.seller_reputation_pct) in (float, int) and 0 <= p.seller_reputation_pct <= 100:
        signals.append(p.seller_reputation_pct)
    reputation = sum(signals) / len(signals) if signals else None
    fresh = bound(100 * ((expires_at(p, settings) - now) / lifetime(p, settings)))
    dims = dict(history=historical, saving=saving, commercial=commercial,
                comparison=comparison, reputation=reputation, freshness=fresh)
    total = 0
    for (key, value), weight in zip(dims.items(), weights(settings.ranking_weights)):
        if value is None:
            reasons.append("ausente_" + key)
        total += weight * (20 if value is None else bound(value)) / 100
    return Score(round(bound(total), 4), dims, tuple(reasons))
