"""Coleções locais de entradas pré-filtradas (produto, destinos, link)."""
import json
from collections import Counter, defaultdict
from dataclasses import dataclass

import admission
from availability import availability
from content_readiness import Readiness, assess_content
from finds import DEFAULT, Theme, identify, score_find, words
from models import Product
from pricing import Calculation, calculate
from ranking import Confidence, Score, confidence
from revalidation import review
from selection import associations, histories


@dataclass(frozen=True)
class Policy:
    theme: Theme = DEFAULT
    quantity: int = 5
    min_score: float = 35
    min_confidence: float = 25
    min_content: float = 25
    per_term: int = 2
    marketplace: str = ""

    def __post_init__(self):
        if not isinstance(self.theme, Theme) or not isinstance(self.marketplace, str):
            raise ValueError("Tema ou fonte inválida")
        for value in (self.quantity, self.per_term):
            if type(value) is not int or not 1 <= value <= 100:
                raise ValueError("Limite inválido")
        for value in (self.min_score, self.min_confidence, self.min_content):
            if type(value) not in (float, int) or not 0 <= value <= 100:
                raise ValueError("Mínimo inválido")


def policy(raw):
    options = json.loads(raw)
    if not isinstance(options, dict):
        raise ValueError("Coleção inválida")
    if "theme" in options:
        options["theme"] = Theme(**options["theme"])
    return Policy(**options)


@dataclass(frozen=True)
class Entry:
    product: Product
    canonical: str | None
    terms: tuple
    cost: Calculation
    score: Score
    trust: Confidence
    content: Readiness


@dataclass(frozen=True)
class Collection:
    theme: str
    items: tuple[Entry, ...]
    metrics: dict


def compose(conn, ready, rule, settings, now, *, metadata=None, failed=(), _matches=None, observe=None):
    # O ciclo já selecionou a observação mais recente. Não recuperar uma versão anterior.
    latest = {}
    for p, _, link in ready:
        if p.dedupe_key not in latest or p.fetched_at >= latest[p.dedupe_key][0].fetched_at:
            latest[p.dedupe_key] = (p, link)
    candidates = {}
    rejected = Counter()
    for key, (p, link) in latest.items():
        if rule.marketplace and p.source != rule.marketplace:
            continue
        try:
            match = _matches[key] if _matches is not None else identify(p, rule.theme, settings, now)
            if not match:
                continue
            check = review(p, settings, link, now, failed=key in failed)
            if not check.allowed:
                rejected[check.status] += 1
                continue
            cost = check.cost or calculate(p, now)
            content = assess_content(p, (metadata or {}).get(key))
            candidates[key] = (p, match, cost, content)
        except (ValueError, TypeError, ArithmeticError):
            rejected["dados_invalidos"] += 1

    groups = defaultdict(list)
    products = [item[0] for item in candidates.values()]
    for p, canonical, level, _ in associations(conn, products, now):
        groups[canonical or "missing:" + p.dedupe_key].append((p, canonical, level))
    decisions = Counter()
    pool = []
    for group, hist in histories(conn, groups):
        for p, canonical, level in group:
            _, match, cost, content = candidates[p.dedupe_key]
            trust = confidence(p, hist, cost, availability(p, settings, now), level, settings, now)
            grade = score_find(p, match, settings, now, content=content.score)
            if not admission.accept(p, grade, trust, hist, settings, decisions, match=match, observe=observe):
                rejected["admissão"] += 1
                continue
            if (grade.total < rule.min_score or trust.total < rule.min_confidence
                    or content.score < rule.min_content):
                rejected["minimos"] += 1
                continue
            pool.append(Entry(p, canonical, match.terms, cost, grade, trust, content))
    pool.sort(key=lambda x: (-x.score.total, -x.trust.total, -x.product.fetched_at.timestamp(),
                             x.product.dedupe_key))
    chosen = []
    seen = set()
    counts = Counter()
    for row in pool:
        title = words(row.product.title)
        if (row.canonical and row.canonical in seen) or title in seen:
            rejected["similar"] += 1
            continue
        if any(counts[t] >= rule.per_term for t in row.terms):
            rejected["diversidade"] += 1
            continue
        chosen.append(row)
        seen.update((title, row.canonical))
        counts.update(row.terms)
        if len(chosen) >= rule.quantity:
            break
    n = len(chosen)
    metrics = dict(candidates=len(products), selected=n, rejected=rejected,
                   confidence=round(sum(x.trust.total for x in chosen)/n, 2) if n else None,
                   coverage=round(sum(x.trust.coverage for x in chosen)/n, 4) if n else None,
                   score=round(sum(x.score.total for x in chosen)/n, 2) if n else None)
    if settings.admission_mode != "disabled":
        metrics["admission"] = decisions
    return Collection(rule.theme.name, tuple(chosen), metrics)


def plan(conn, thematic, candidates, ready, builder, rule, settings, now, failed, *, observe=None):
    attempted = {p.dedupe_key for p, _ in candidates}
    promotions = {entry[0].dedupe_key: entry for entry in ready}
    entries = {}
    matches = {}
    for p, names, match in thematic:
        matches[p.dedupe_key] = match
        key = p.dedupe_key
        if key in attempted:
            if key in promotions:
                entries[key] = promotions[key]
            continue
        try:
            link = builder.build(p)
        except (ValueError, TypeError, LookupError, AttributeError, ArithmeticError, RuntimeError):
            continue
        entries[key] = (p, names, link)
    collection = compose(conn, entries.values(), rule, settings, now, failed=failed, _matches=matches, observe=observe)
    collection.metrics["overlap"] = sum(x.product.dedupe_key in promotions for x in collection.items)
    return collection, entries


def merge(conn, featured, ordered, promotions, collection, consumed, now):
    yield from featured
    used = {row.canonical for row in collection.items
            if row.canonical and row.product.dedupe_key in consumed}
    duplicates = set()
    if used:
        products = [entry[0] for entry in promotions]
        duplicates = {p.dedupe_key for p, canonical, _, _ in associations(conn, products, now)
                      if canonical in used}
    for entry in ordered:
        if entry[0].dedupe_key not in duplicates:
            yield entry
