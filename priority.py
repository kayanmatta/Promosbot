"""Ordem local da rodada, sem alterar a identidade de entrega."""
import heapq
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from commercial import instant
from discovery import configured
from models import Product


@dataclass(frozen=True)
class Candidate:
    product: Product
    score: float
    confidence: int
    canonical: str | None = None
    recent: int = 0
    confirmed_coupon: bool = False


def category(p):
    return p.category_key if p.category_key != "other" else (p.source, p.category or p.source_category_id)


def prioritize(rows, settings, now, *, audience=(), consumed=None, reasons=None):
    """Sem consumed simula sucesso. No envio o chamador confirma cada consumo."""
    watches = {(w.source, w.id): w for w in configured("{}", settings.watchlist)[1] if w.enabled}
    pending = {}
    heap = []
    counts = Counter()
    seen = set()
    for row in rows:
        p = row.product
        watch = watches.get((p.source, p.external_id))
        bonus = 0
        if watch and (watch.target is None or p.price <= watch.target):
            bonus = 1 + watch.priority / 25
        if row.confirmed_coupon and p.promotion and p.promotion.expires:
            if now < instant(p.promotion.expires) <= now + timedelta(hours=1):
                bonus += 2
        if p.category_key in audience:
            bonus += 4
        base = .8 * row.score + .2 * row.confidence + bonus - min(row.recent, 3) * 3
        tie = (-row.confidence, -p.fetched_at.timestamp(), p.dedupe_key)
        pending[p.dedupe_key] = (row, base)
        heap.append((-base, tie))
    heapq.heapify(heap)
    # As penalidades só crescem. Recalcular o topo basta para obter o máximo.
    while heap:
        neg, tie = heapq.heappop(heap)
        key = tie[-1]
        row, base = pending[key]
        p = row.product
        cat = ("category", category(p))
        source = ("source", p.source)
        band = ("band", bisect_right((50, 200, 1000), p.price))
        if row.canonical and row.canonical in seen:
            if reasons is not None:
                reasons["equivalente"] += 1
            continue
        if counts[cat] >= settings.max_per_category_per_cycle:
            if reasons is not None:
                reasons["limite_categoria"] += 1
            continue
        adjusted = base - 8 * counts[cat] - 6 * counts[source] - 2 * counts[band]
        if -adjusted > neg:
            heapq.heappush(heap, (-adjusted, tie))
            continue
        yield row
        if consumed is None or key in consumed:
            counts.update((cat, source, band))
            if row.canonical:
                seen.add(row.canonical)
            if consumed is None and counts.total() >= 3 * settings.max_posts_per_cycle:
                break
