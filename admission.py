"""Política experimental aplicada somente depois dos controles obrigatórios."""
from dataclasses import dataclass

import product_quality
import selection
from discount_quality import assess


def thresholds(raw):
    values = tuple(float(v) for v in raw.split(","))
    if len(values) != 4 or not all(0 <= v <= 100 for v in values):
        raise ValueError("Limites de admissão inválidos")
    return values


@dataclass(frozen=True)
class Decision:
    status: str
    reasons: tuple
    quality: product_quality.Quality
    opportunity: float
    confidence: int


def decide(p, grade, trust, history, settings, *, match=None):
    quality = product_quality.evaluate(p, settings)
    analysis = assess(p, history)
    veto = set(quality.conflicts) | set(trust.contradictions)
    if analysis.status == "dados_inconsistentes":
        veto.add("precos")
    if p.refresh_failed or not p.is_valid():
        veto.add("integridade")
    if quality.context[-2] == "ssd" and "capacity" in quality.unknown and "inferred_capacity" not in quality.positive:
        veto.add("capacidade_indefinida")
    if veto:
        return Decision("REJECTED", tuple(sorted(veto)), quality, grade.total, trust.total)

    limits = thresholds(settings.find_admission if match else settings.promo_admission)
    values = (quality.score, grade.total, trust.total, quality.relevance)
    reasons = [key for key, value, limit in zip(("qualidade", "oportunidade", "confiança", "relevância"),
                                               values, limits) if value < limit]
    if analysis.status == "possivel_desconto_artificial":
        reasons.append(analysis.status)
    elif not match and analysis.status != "evidencia_favoravel":
        reasons.append(analysis.status)
    if "cupom" in trust.negative or "cupom" in trust.unknown:
        reasons.append("cupom_condicional")
    essential = product_quality.SPEC.get(quality.context[-2], ())
    if quality.context[-2] not in product_quality.SIMPLE and any(
            k in quality.unknown and "inferred_" + k not in quality.positive for k in essential):
        reasons.append("especificação_essencial_ausente")
    if "rating" in quality.negative:
        reasons.append("nota_baixa")
    if match and not (match.terms and "title" in quality.positive and
                      ("description" in quality.positive or quality.dimensions["specifications"])):
        reasons.append("utilidade_insuficiente")
    if reasons:
        return Decision("REVIEW", tuple(reasons), quality, grade.total, trust.total)
    return Decision("APPROVED", ("tema_e_conteudo" if match else analysis.status,), quality, grade.total, trust.total)


def accept(p, grade, trust, history, settings, metrics, *, match=None, observe=None):
    if settings.admission_mode == "disabled":
        return True
    try:
        result = decide(p, grade, trust, history, settings, match=match)
    except (ValueError, TypeError, AttributeError, ArithmeticError, LookupError):
        metrics["REJECTED"] += 1
        metrics["erro_avaliacao"] += 1
        return settings.admission_mode == "shadow"
    if observe:
        observe("achadinhos" if match else "promocoes", p, result)
    metrics[result.status] += 1
    metrics.update(result.reasons)
    return settings.admission_mode == "shadow" or result.status == "APPROVED"


def promotions(conn, ready, settings, now, failed, metrics, *, observe=None):
    if settings.admission_mode == "disabled":
        return ready
    details = {}
    try:
        selection.evaluate(conn, ready, settings, now, {}, failed, details=details)
    except (ValueError, TypeError, AttributeError, ArithmeticError, LookupError):
        metrics["erro_avaliacao"] += len(ready)
        return ready if settings.admission_mode == "shadow" else []
    allowed = []
    for entry in ready:
        p = entry[0]
        row = details.get(p.dedupe_key)
        if row is None:
            metrics.update(("REJECTED", "revalidação"))
            if settings.admission_mode == "shadow":
                allowed.append(entry)
        elif accept(p, *row, settings, metrics, observe=observe):
            allowed.append(entry)
    return allowed
