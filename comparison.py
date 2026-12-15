"""Consulta analítica de um produto canônico. Nenhuma alteração na fila."""
import json
from dataclasses import dataclass, field

import identity
import matching
from availability import availability
from revalidation import commercial_review
from discount_quality import Assessment, assess
from main import latest_observations, valid_product
from models import Product
from pricing import Calculation, calculate, lowest_confirmed


@dataclass(frozen=True)
class Observed:
    product: Product
    stock: str
    cost: Calculation
    quality: Assessment
    alternatives: tuple[Calculation, ...]


@dataclass
class Comparison:
    canonical_id: str
    offers: dict[str, Observed] = field(default_factory=dict)
    excluded: dict[str, str] = field(default_factory=dict)
    lowest_advertised: tuple = ()
    lowest_total: tuple = ()
    explanation: str = ""
    confidence: str = "nenhuma"


def _members(conn, canonical_id, keys):
    # 200 trincas por lote, abaixo do limite histórico de 999 parâmetros.
    found = set()
    for pos in range(0, len(keys), 200):
        chunk = keys[pos:pos + 200]
        placeholders = ",".join("(?,?,?)" for _ in chunk)
        rows = conn.execute(f"""WITH wanted(s,e,f) AS (VALUES {placeholders})
            SELECT l.source,l.external_id,l.fingerprint FROM wanted w
            JOIN listings l ON l.source=w.s AND l.external_id=w.e AND l.fingerprint=w.f
            WHERE l.canonical_id=?""", [x for key in chunk for x in key] + [canonical_id])
        found.update(rows)
    return found


def _minima(offers, attribute):
    amounts = {k: getattr(v.cost, attribute) for k, v in offers.items()}
    if None in amounts.values():
        return ()
    low = min(amounts.values())
    return tuple(sorted(k for k, amount in amounts.items() if amount == low))


def compare(store, canonical_id, products, settings, now):
    result = Comparison(canonical_id)
    row = store.conn.execute("SELECT profile FROM canonical_products WHERE id=?", (canonical_id,)).fetchone()
    if not row or matching.evidence(json.loads(row[0]))[1] != "alta":
        result.explanation = "Identidade sem GTIN ou marca e MPN confiáveis."
        return result
    result.confidence = "alta"
    candidates = {}
    for key, p in latest_observations(products, [], now).items():
        if not valid_product(p) or p.recheck_after or p.refresh_failed or p.fetched_at > now:
            result.excluded[key] = "Preço, moeda ou atualização inconclusiva."
            continue
        state = availability(p, settings, now)
        if state not in ("available", "limited"):
            result.excluded[key] = f"Disponibilidade sem confirmação atual ({state})."
            continue
        try:
            check = commercial_review(p, settings, now)
        except (ValueError, ArithmeticError, TypeError):
            result.excluded[key] = "Condições inválidas."
            continue
        if not check.allowed:
            result.excluded[key] = check.reason
            continue
        candidates[identity.key(p)[0]] = (p, state, check.cost)
    members = _members(store.conn, canonical_id, list(candidates))
    if members:
        cutoff = min(candidates[k][0].fetched_at for k in members)
        history = store.history(canonical_id=canonical_id, before=cutoff)
    for lookup, (p, state, reviewed) in candidates.items():
        if lookup not in members:
            result.excluded[p.dedupe_key] = "Anúncio ou variante sem associação compatível."
            continue
        try:
            cost = reviewed or calculate(p, now)
            alternatives = tuple(calculate(p, now, payment=mode)
                                 for mode in ("cash", "pix", "installment_total")
                                 if cost.terms_verified and getattr(p.terms, mode) is not None)
        except ValueError:
            result.excluded[p.dedupe_key] = "Valores comerciais inválidos."
            continue
        result.offers[p.dedupe_key] = Observed(p, state, cost, assess(p, history), alternatives)
    if len({entry.product.source for entry in result.offers.values()}) < 2:
        result.explanation = "Menos de duas fontes comparáveis."
        return result
    result.lowest_advertised = _minima(result.offers, "announced")
    result.lowest_total = lowest_confirmed((k, v.cost) for k, v in result.offers.items())
    if not result.lowest_total:
        result.explanation = "Somente preços anunciados. Há frete desconhecido ou condição específica."
    else:
        title = "Empate no menor total" if len(result.lowest_total) > 1 else "Menor total"
        result.explanation = title + " entre as ofertas comparáveis observadas, com frete e sem abater cashback."
    return result
