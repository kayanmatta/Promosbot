"""Planejamento local, sem I/O. Uma instância por adaptador, por processo."""
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from itertools import zip_longest

from categories import LABELS


@dataclass(frozen=True)
class Watch:
    source: str
    id: str
    target: float | None = None
    every: int = 1
    priority: int = 0
    enabled: bool = True


@dataclass(frozen=True)
class Query:
    strategy: str
    category: str
    term: str


def configured(categories, watches):
    groups = json.loads(categories or "{}")
    items = json.loads(watches or "[]")
    if not isinstance(groups, dict) or not isinstance(items, list) or len(items) > 200:
        raise ValueError()
    for name, terms in groups.items():
        if name not in LABELS or not isinstance(terms, list) or not 1 <= len(terms) <= 30:
            raise ValueError()
        if any(not isinstance(term, str) or not term.strip() or len(term) > 100 for term in terms):
            raise ValueError()
    result = {}
    for row in items:
        w = Watch(**row)
        if not (isinstance(w.source, str) and re.fullmatch("[a-z0-9_-]{1,50}", w.source)
                and isinstance(w.id, str) and re.fullmatch("[a-zA-Z0-9_.-]{1,128}", w.id)
                and type(w.every) is int and 1 <= w.every <= 10000
                and type(w.priority) is int and 0 <= w.priority <= 100
                and type(w.enabled) is bool
                and (w.target is None or type(w.target) in (int, float)
                     and math.isfinite(w.target) and w.target > 0)):
            raise ValueError()
        if (w.source, w.id) in result:
            raise ValueError()
        result[w.source, w.id] = w
    return groups, list(result.values())


def rotate(values, step):
    if not values:
        return []
    index = step % len(values)
    return values[index:] + values[:index]


class Planner:
    def __init__(self, source, groups=None, watches=()):
        self.groups = groups or {}
        self.watches = [w for w in watches if w.enabled and w.source == source]
        self.cycle = -1

    def begin(self):
        self.cycle += 1
        self.metrics = Counter()
        due = [w for w in self.watches if self.cycle % w.every == 0]
        self.due = {w.id: w for w in sorted(due, key=lambda w: -w.priority)}
        self.promoted = set()

    def queries(self, terms, popular=False):
        groups = []
        if terms:
            kind = "popular" if popular else "keyword"
            groups.append([Query(kind, "other", t) for t in terms])
        if not popular:
            for category, values in self.groups.items():
                groups.append([Query("category", category, t.strip()) for t in values])
        rounds = [rotate(group, self.cycle // len(groups)) for group in rotate(groups, self.cycle)]
        unique = {}
        for row in zip_longest(*rounds):
            for query in row:
                if query:
                    unique.setdefault(query.term, query)
        return list(unique.values())

    def prioritize(self, rows, field, slots, budget):
        # Só reorganiza dados já recebidos. Não gera consultas de ID.
        quota = min(slots // 2, budget.policy.products // 2 - len(self.promoted))
        if not self.due or quota <= 0:
            yield from rows
            return
        found = {}
        for row in rows:
            if budget.clock() >= budget.end:
                budget.truncated = True
                return
            if isinstance(row, dict) and field in row and str(row[field]) in self.due:
                found[str(row[field])] = row
        selected = [key for key in self.due if key in found and key not in self.promoted][:quota]
        self.promoted.update(selected)
        for key in selected:
            yield found[key]
        for row in rows:
            if not isinstance(row, dict) or str(row.get(field)) not in selected:
                yield row

    def summarize(self, products):
        counts = Counter()
        for item in products:
            counts[item.category_key] += 1
            watch = self.due.get(item.external_id)
            if watch and item.is_valid():
                self.metrics["watch"] += 1
                if watch.target is not None and item.price <= watch.target:
                    self.metrics["target"] += 1
        return dict(strategies=dict(self.metrics), categories=dict(counts))
