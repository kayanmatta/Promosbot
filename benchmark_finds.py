"""Simulação local sem transporte real, com relógio fixo e SQLite em memória."""
from dataclasses import replace
from time import perf_counter

from commercial import Availability
from main import pending_candidates
from storage import SeenStore
from tests.test_commercial import promo
from tests.test_cycle import FakeChannel, NOW, run, settings
from tests.test_find_collections import lamp

RULE = '{"quantity":10,"per_term":10}'


def scenarios():
    identity = {"gtin": "4006381333931"}
    return [
        lamp("util"),
        replace(lamp("imagem"), image_url="https://images.example.org/a.jpg"),
        lamp("caro", price=300, sold_count=9000, original_price=500),
        replace(lamp("indisponivel"), title="Luminária modular", unavailable=True),
        lamp("cupom", promotion=promo(first_purchase=True), availability=Availability("available", "fixture")),
        lamp("a", identity=identity),
        lamp("b", source="outra", identity=identity),
        lamp("ambos", original_price=80),
    ]


def simulate():
    from affiliate import Link
    from find_collections import compose, policy
    products = scenarios()
    cfg = settings(require_affiliate=False)
    with SeenStore(":memory:") as db:
        promos = pending_candidates(products, [], db, ["test"], cfg, NOW)
        db.record_prices(products)
        ready = [(p, ["test"], Link(p.url, False)) for p in products]
        result = compose(db.conn, ready, policy(RULE), cfg, NOW)
        return ([p.external_id for p, _ in promos],
                [(r.product.external_id, r.score.total, r.trust.total) for r in result.items])


def measure(mode):
    items = [lamp(i, original_price=80 if i % 2 else None) for i in range(1000)]
    cfg = settings(finds_mode=mode, finds_collection=RULE)
    with SeenStore(":memory:") as db:
        count = 0

        def trace(sql):
            nonlocal count
            count += 1

        db.conn.set_trace_callback(trace)
        start = perf_counter()
        report, _ = run(cfg, [FakeChannel("test")], db, items)
        return mode, round(perf_counter()-start, 4), count, report.posted, report.finds


if __name__ == "__main__":
    print(simulate())
    for mode in ("disabled", "shadow", "active"):
        print(measure(mode))
