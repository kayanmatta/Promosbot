"""Análise local das ofertas já filtradas. Somente leitura no SQLite."""
import json
import demand
from collections import Counter, defaultdict
from datetime import timedelta, timezone
from itertools import groupby

import identity
import matching
import ranking
from availability import availability
from price_analysis import summarize
from pricing import calculate, lowest_confirmed
from priority import Candidate, category, prioritize
from revalidation import review


def associations(conn, products, now):
    since = (now - timedelta(days=7)).isoformat()
    for pos in range(0, len(products), 150):
        chunk = products[pos:pos+150]
        values = ",".join("(?,?,?,?,?)" for _ in chunk)
        params = []
        levels = []
        for i, p in enumerate(chunk):
            lookup, encoded = identity.key(p)
            levels.append(matching.evidence(json.loads(encoded))[1])
            params.extend((i, *lookup, p.dedupe_key))
        rows = conn.execute(f"""WITH w(i,s,e,f,k) AS (VALUES {values})
            SELECT i,l.canonical_id,count(d.channel) FROM w
            LEFT JOIN listings l ON l.source=s AND l.external_id=e AND l.fingerprint=f
            LEFT JOIN deliveries d ON d.dedupe_key=k AND d.sent_at>=?
            GROUP BY i,l.canonical_id""", [*params, since])
        for i, canonical, recent in rows:
            yield chunk[i], canonical, levels[i], recent


def histories(conn, groups):
    keys = list(groups)
    for pos in range(0, len(keys), 200):
        chunk = keys[pos:pos+200]
        params = []
        ends = []
        for i, key in enumerate(chunk):
            end = min(p.fetched_at for p, *_ in groups[key]).astimezone(timezone.utc)
            ends.append(end)
            params.extend((i, key, (end - timedelta(days=30)).isoformat(), end.isoformat()))
        values = ",".join("(?,?,?,?)" for _ in chunk)
        rows = conn.execute(f"""WITH w(i,k,a,b) AS (VALUES {values})
            SELECT i,l.source,o.observed_at,o.price FROM w
            LEFT JOIN listings l ON l.canonical_id=k
            LEFT JOIN observations o ON o.listing_id=l.id AND o.currency='BRL'
            AND o.observed_at>=a AND o.observed_at<b
            ORDER BY i,o.observed_at,l.id""", params)
        for i, series in groupby(rows, lambda r: r[0]):
            data = (r[1:] for r in series if r[2] is not None)
            yield groups[chunk[i]], summarize(data, ends[i], 30, 5, None, "BRL")


def evaluate(conn, ready, settings, now, metrics, failed=(), *, details=None):
    groups = defaultdict(list)
    sales = defaultdict(list)
    reasons = Counter()
    products = []
    costs = {}
    for p, _, link in ready:
        try:
            result = review(p, settings, link, now, failed=p.dedupe_key in failed)
            if not result.allowed:
                reasons[result.status] += 1
                continue
            costs[p.dedupe_key] = result.cost or calculate(p, now)
            products.append(p)
            units = demand.counter(p.sold_count).exact
            if units is not None and p.source != "shopee" and p.category_key not in (None, "outros", "other"):
                sales[p.source, p.category_key].append(units)
        except (ValueError, ArithmeticError, TypeError):
            reasons["calculo_invalido"] += 1
    for values in sales.values():
        values.sort()
    for p, canonical, level, recent in associations(conn, products, now):
        cost = costs[p.dedupe_key]
        # Chave sintética só para agrupar isoladamente anúncios ainda sem vínculo.
        groups[canonical or "missing:" + p.dedupe_key].append(
            (p, canonical, level, recent, cost, availability(p, settings, now)))
    rows = []
    coverage = 0
    for group, hist in histories(conn, groups):
        comparable = {p.dedupe_key: cost for p, _, level, _, cost, stock in group
                      if level == "alta" and stock in ("available", "limited")}
        winners = set(lowest_confirmed(comparable.items()))
        for p, canonical, level, recent, cost, stock in group:
            comparison = None
            popularity = demand.popularity(p.source, demand.counter(p.sold_count), sales[p.source, p.category_key])
            if winners and p.dedupe_key in comparable:
                comparison = 100 if p.dedupe_key in winners else 25
            grade = ranking.score(p, hist, cost, stock, settings, now,
                                  comparison=comparison, popularity=popularity)
            trust = ranking.confidence(p, hist, cost, stock, level, settings, now)
            if details is not None:
                details[p.dedupe_key] = (grade, trust, hist)
            coverage += trust.coverage
            reasons[grade.reasons[0]] += 1
            reasons[trust.level] += 1
            rows.append(Candidate(p, grade.total, trust.total, canonical if level == "alta" else None,
                                  recent, cost.status == "confirmed"))
    n = max(1, len(rows))
    metrics.update(count=len(rows), score=round(sum(r.score for r in rows)/n, 2),
                   confidence=round(sum(r.confidence for r in rows)/n, 2),
                   coverage=round(coverage/n, 4), reasons=reasons)
    return rows


def ordered(conn, ready, settings, now, metrics, consumed, failed, extra=()):
    rows = evaluate(conn, ready + list(extra) if extra else ready, settings, now, metrics, failed)
    by_key = {entry[0].dedupe_key: entry for entry in ready}
    reasons = metrics["reasons"]
    if settings.ranking_mode == "shadow":
        legacy = []
        counts = Counter()
        for p, _, _ in ready:
            if counts[category(p)] < settings.max_per_category_per_cycle:
                legacy.append(p.dedupe_key)
                counts[category(p)] += 1
                if len(legacy) >= settings.max_posts_per_cycle:
                    break
        smart = [r.product.dedupe_key for r in prioritize(rows, settings, now, reasons=reasons)]
        metrics.update(simulated_selected=len(smart), legacy_projected=len(legacy),
                       overlap=len(set(legacy) & set(smart)), same_order=legacy == smart)
        return ready

    def stream():
        for row in prioritize(rows, settings, now, consumed=consumed, reasons=reasons):
            reasons["priorizada"] += 1
            yield by_key[row.product.dedupe_key]
    return stream()


def historical_opportunities(conn, pending, settings, now):
    """Porta adicional conservadora para desconto anunciado abaixo do mínimo."""
    from discount_quality import assess

    groups = defaultdict(list)
    names = {p.dedupe_key: channels for p, channels in pending}
    for p, canonical, level, _ in associations(conn, [p for p, _ in pending], now):
        if (canonical and level == "alta" and not p.refresh_failed
                and p.fetched_at <= now and availability(p, settings, now) in ("available", "limited")):
            groups[canonical].append((p,))
    for group, hist in histories(conn, groups):
        for (p,) in group:
            if assess(p, hist).status == "evidencia_favoravel":
                yield p, names[p.dedupe_key]
