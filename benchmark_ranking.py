"""Benchmark offline com base efêmera. Limite por cenário em subprocesso."""
import gc
import subprocess
import sys
import tracemalloc
from dataclasses import replace
from datetime import timedelta
from time import perf_counter

from affiliate import Link
from main import pending_candidates
from priority import prioritize
from selection import evaluate
from storage import SeenStore
from tests.test_cycle import NOW, offer, settings


def measure(n):
    cfg = settings(ranking_mode="intelligent", require_affiliate=False)
    items = [offer(i) for i in range(n)]
    with SeenStore(":memory:") as db:
        db.record_prices(replace(p, price=100, fetched_at=NOW-timedelta(days=1)) for p in items)
        count = 0

        def trace(sql):
            nonlocal count
            count += 1

        db.conn.set_trace_callback(trace)
        gc.collect()
        tracemalloc.start()
        start = perf_counter()
        eligible = pending_candidates(items, [], db, ["test"], cfg, NOW)
        seconds = perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1] / 1048576
        tracemalloc.stop()
        print(n, len(eligible), round(seconds, 3), count, round(peak, 2), flush=True)
        ready = [(p, names, Link(p.url, False)) for p, names in eligible]
        count = 0
        start = perf_counter()
        rows = evaluate(db.conn, ready, cfg, NOW, {})
        list(prioritize(rows, cfg, NOW))
        print("ranking", len(rows), round(perf_counter()-start, 3), count, flush=True)


def simulate():
    from tests.test_commercial import promo
    from tests.test_pricing import terms
    from commercial import Availability

    cfg = settings(require_affiliate=False, price_history_filter=False,
                   max_posts_per_cycle=20, max_per_category_per_cycle=20)
    stock = Availability("available", "fixture")
    identity = {"gtin": "4006381333931"}

    def item(name, price, **kw):
        defaults = dict(availability=stock, terms=terms(shipping=0))
        return replace(offer(name, price), **dict(defaults, **kw))

    products = [
        item("favoravel", 65), item("artificial", 99, original_price=300),
        item("popular", 79, sold_count=50000, rating=5, rating_count=200),
        item("desconhecido", 45, sold_count=1),
        item("condicional", 75, promotion=promo(first_purchase=True)),
        item("incerta", 50, availability=None, terms=None, cached=True),
        item("sem_historico", 25),
        item("loja_a", 60, identity=identity),
        item("loja_b", 70, source="outra", identity=identity),
        item("vencida", 30, fetched_at=NOW-timedelta(days=40)),
    ]
    with SeenStore(":memory:") as db:
        db.record_prices(replace(p, price=82 if p.external_id == "popular" else 100,
                                 fetched_at=NOW-timedelta(days=i), cached=False)
                         for p in products if p.external_id not in ("sem_historico", "incerta")
                         for i in range(1, 16))
        eligible = pending_candidates(products, [], db, ["test"], cfg, NOW)
        ready = [(p, names, Link(p.url, False)) for p, names in eligible]
        rows = evaluate(db.conn, ready, cfg, NOW, {})
        legacy = [p.external_id for p, _ in eligible]
        smart = [r.product.external_id for r in prioritize(rows, cfg, NOW)]
        return legacy, smart, {r.product.external_id: (r.score, r.confidence) for r in rows}


if __name__ == "__main__":
    if sys.argv[1:] == ["simulate"]:
        print(simulate())
        sys.exit(0)
    if len(sys.argv) > 1:
        measure(int(sys.argv[1]))
    else:
        for size in (1000, 10000, 50000):
            try:
                subprocess.run([sys.executable, __file__, str(size)], timeout=120, check=True)
            except subprocess.TimeoutExpired:
                print("Limite de 120 s", size)
