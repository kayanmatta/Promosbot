"""Benchmark local. Apenas dados sintéticos, sem canais ou configuração externa."""
import argparse
import ctypes
import json
import platform
import sqlite3
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import Settings
from main import pending_candidates
from models import Product
from storage import SeenStore

NOW = datetime(2026, 1, 9, tzinfo=timezone.utc)


def peak_mib():
    if sys.platform == "win32":
        # PROCESS_MEMORY_COUNTERS começa por dois DWORDs e oito SIZE_T.
        class Memory(ctypes.Structure):
            _fields_ = [("size", ctypes.c_ulong), ("faults", ctypes.c_ulong),
                        ("values", ctypes.c_size_t * 8)]
        data = Memory()
        data.size = ctypes.sizeof(data)
        if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(data), data.size):
            return round(data.values[0] / 1048576, 1)
        return None
    import resource
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss /
                 (1048576 if sys.platform == "darwin" else 1024), 1)


def fixture(i, source="shop_a"):
    capacity = "500GB" if i % 2 else "1TB"
    attrs = dict(brand="Demo", mpn=f"sku-{i}", model=f"ssd-{i // 2}", capacity=capacity)
    return Product(source, str(i), f"SSD {capacity}", f"https://example.invalid/{i}",
                   100, 200, identity=attrs, fetched_at=NOW)


def run(db, size, mode, timeout):
    conn = db.conn
    deadline = time.monotonic() + timeout
    stages = {}

    def check():
        if time.monotonic() >= deadline:
            raise TimeoutError("limite por cenário")

    @contextmanager
    def measure(name):
        counts = dict(sql=0, commits=0, reads=0)

        def trace(sql):
            counts["sql"] += 1
            counts["commits"] += int(sql.startswith("COMMIT"))
            counts["reads"] += int(sql.lstrip().startswith("SELECT"))

        conn.set_trace_callback(trace)
        start = time.perf_counter()
        try:
            yield
        finally:
            conn.set_trace_callback(None)
            counts["seconds"] = round(time.perf_counter() - start, 4)
            stages[name] = counts
            print(name, counts, flush=True)
        check()

    products = [fixture(i) for i in range(size)]
    others = [fixture(i, "shop_b") for i in range(0, size, 5)]

    def write(rows):
        def checked():
            for p in rows:
                check()
                yield p
        if mode == "single":
            for p in checked():
                db.record_price(p)
        else:
            db.record_prices(checked())

    def resolve(rows):
        results = map(db.resolve_listing, rows) if mode == "single" else db.resolve_listings(rows)
        for link in results:
            check()
            yield link

    with measure("identity"):
        links = list(resolve(products))
    with measure("matching"):
        for found, link in zip(resolve(others), links[::5], strict=True):
            if found.canonical_id != link.canonical_id:
                raise AssertionError("associação incorreta")
    with measure("insert"):
        write(replace(p, fetched_at=NOW - timedelta(days=2)) for p in products + others)
    with measure("update"):
        write(replace(p, price=95, fetched_at=NOW - timedelta(days=1)) for p in products)
        write(replace(p, price=95, fetched_at=NOW - timedelta(days=1)) for p in products[::10])
    with measure("history"):
        for link in links:
            check()
            db.history(before=NOW, canonical_id=link.canonical_id)
    with measure("selection"):
        candidates = pending_candidates(products + products[::10], [], db, ["test"], Settings(), NOW)
        if len(candidates) != size:
            raise AssertionError(len(candidates))
    with measure("queue"):
        db.stage(((p, ["a", "b"], NOW + timedelta(hours=1)) for p in products[::10]), NOW)
        db.recover_queue(NOW, 5)
        if len(db.load_backlog()) != len(products[::10]):
            raise AssertionError("fila")
        for product in products[::100]:
            check()
            job = db.claim(product, "a", NOW)
            db.finish(job, "RETRY", NOW, retry_at=NOW + timedelta(minutes=5))

    plans = {}
    for name, sql in {
        "identity": "SELECT id FROM listings WHERE source='a' AND external_id='1' AND fingerprint='x'",
        "matching": "SELECT c.profile FROM match_keys k JOIN canonical_products c ON c.id=k.canonical_id "
                    "WHERE token='x' LIMIT 33",
        "history": "SELECT o.price FROM listings l JOIN observations o ON o.listing_id=l.id "
                   "WHERE l.canonical_id='x' AND currency='BRL' AND observed_at>='2025' ORDER BY observed_at,l.id",
        "median": "SELECT price FROM price_history WHERE dedupe_key='x' AND seen_at>='2025'",
        "retention": "DELETE FROM observations WHERE observed_at<'2025'",
        "queue": "SELECT payload FROM delivery_queue WHERE state IN ('PENDING','RETRY') ORDER BY id",
    }.items():
        plans[name] = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql)]
    count = conn.execute("SELECT count(*) FROM observations").fetchone()[0]
    if count != 2 * size + len(others):
        raise AssertionError("cache")
    pages = conn.execute("PRAGMA page_count").fetchone()[0]
    page_size = conn.execute("PRAGMA page_size").fetchone()[0]
    return dict(size=size, mode=mode, stages=stages, plans=plans, peak=peak_mib(),
                db_mib=round(pages * page_size / 1048576, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("size", type=int, choices=[1000, 10000, 50000])
    parser.add_argument("mode", choices=["single", "batch"])
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    print(platform.system(), platform.release(), platform.machine(), platform.python_version(), sqlite3.sqlite_version)
    with tempfile.TemporaryDirectory() as tmp, SeenStore(str(Path(tmp) / "bench.db")) as store:
        try:
            print(json.dumps(run(store, args.size, args.mode, args.timeout)))
        except TimeoutError:
            print("Prazo esgotado. A última etapa pode estar incompleta.", flush=True)
            sys.exit(2)
