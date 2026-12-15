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


def rating_volume(p):
    if "rating_count" in p.enrichment.get("ambiguous", ()):
        return None
    count = p.rating_count
    if count is None:
        count = p.enrichment.get("explicit", {}).get("rating_count", {}).get("value")
    return count if type(count) is int and count > 0 else None


def score(p, history, cost, stock, settings, now, *, comparison=None, popularity=None, local_file=False):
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

    commercial = {"available": 65, "limited": 65, "unknown": 0}.get(stock, 0)
    if cost.confirmed_total is not None:
        commercial += 35
    if cost.conditional or p.promotion and cost.status != "confirmed":
        commercial = min(commercial, 35)
    signals = []
    count = rating_volume(p) if settings.admission_mode == "active" else p.rating_count
    if (p.rating is not None and 0 <= p.rating <= 5
            and (settings.admission_mode != "active" or count)):
        strength = min(1, math.log10(1 + count) / 2) if type(count) is int and count >= 0 else 0.25
        signals.append(20 + (20 * p.rating - 20) * strength)
    if popularity is not None:
        signals.append(bound(popularity))
    if type(p.seller_reputation_pct) in (float, int) and 0 <= p.seller_reputation_pct <= 100:
        signals.append(p.seller_reputation_pct)
    reputation = sum(signals) / len(signals) if signals else None
    fresh = None if local_file else bound(100 * ((expires_at(p, settings) - now) / lifetime(p, settings)))
    dims = dict(history=historical, saving=saving, commercial=commercial,
                comparison=comparison, reputation=reputation, freshness=fresh)
    total = 0
    for (key, value), weight in zip(dims.items(), weights(settings.ranking_weights)):
        if value is None:
            reasons.append("ausente_" + key)
        total += weight * (0 if value is None else bound(value)) / 100
    return Score(round(bound(total), 4), dims, tuple(reasons))


def thresholds(raw):
    medium, high = map(int, raw.split(","))
    if not 0 < medium < high <= 100:
        raise ValueError("Limites inválidos")
    return medium, high


@dataclass(frozen=True)
class Confidence:
    total: int
    level: str
    coverage: float
    used: tuple
    unknown: tuple
    negative: tuple
    contradictions: tuple


def observation_kind(p, settings, now):
    if p.refresh_failed:
        return "falha_atualizacao"
    if now > expires_at(p, settings):
        return "desatualizada"
    if p.source == "shopee" and settings.shopee_feed_url or p.source in settings.awin_feeds:
        return "feed_repetido_valido" if p.cached else "feed_novo"
    return "cache" if p.cached else "direta"


def confidence(p, history, cost, stock, identity_level, settings, now, *, local_file=False):
    kind = observation_kind(p, settings, now)
    facts = {
        "origem": bool(p.source and p.external_id) or None,
        "recente": now - lifetime(p, settings) / 2 <= p.fetched_at <= now,
        "direta": None if kind == "feed_repetido_valido" else kind in ("direta", "feed_novo"),
        "amostra": history.sufficient or None,
        "cobertura": history.coverage >= .5 or None,
        "fontes": history.sources >= 2 or None,
        "identidade": True if identity_level == "alta" else None,
        "estoque": None if stock == "unknown" else stock in ("available", "limited"),
        "total": cost.confirmed_total is not None or None,
    }
    if local_file:
        facts["direta"] = facts["recente"] = None
    elif kind == "feed_novo":
        facts["arquivo_novo"] = facts.pop("direta")
    if p.promotion or p.coupon:
        facts["cupom"] = (None if cost.status in ("reported", "unknown")
                          else cost.status == "confirmed" and not cost.conditional)
    conflicts = []
    if identity_level == "codigo_invalido":
        conflicts.append("identidade")
    if assess(p, history).status == "dados_inconsistentes":
        conflicts.append("precos")
    if p.fetched_at > now:
        conflicts.append("data")
    if cost.status == "invalid":
        conflicts.append("cupom")
    used = tuple(k for k, v in facts.items() if v is True)
    unknown = tuple(k for k, v in facts.items() if v is None)
    negative = tuple(k for k, v in facts.items() if v is False)
    coverage = 1 - len(unknown) / len(facts)
    total = round(bound(100 * (len(used) - len(negative)) / len(facts)))
    if kind == "desatualizada" or conflicts or stock in ("stale", "removed", "unavailable") or p.refresh_failed:
        total = min(20, total)
    medium, high = thresholds(settings.confidence_levels)
    level = "alta" if total >= high else "media" if total >= medium else "baixa"
    return Confidence(total, level, coverage, used, unknown, negative, tuple(conflicts))
