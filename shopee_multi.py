"""Um marketplace e um corte global, independentemente do número de arquivos."""
import json
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from heapq import nsmallest

from collectors import (ShopeeFeedCollector, _brl, _normalize_item, _shopee_product,
                        _shopee_rejection, bounded)
from models import Product
from product_quality import evaluate
from shopee_cache import Cache, identity, rows
from shopee_discovery import Routes


def consolidate(files, budget):
    # O índice usa hashes de tamanho fixo. Só anúncios repetidos recebem uma lista de origens.
    owners, shared, conflicts = {}, {}, set()
    for name in sorted(files):
        for key, signature in files[name].index.items():
            budget.check()
            first = owners.setdefault(key, name)
            if first != name:
                shared.setdefault(key, [first]).append(name)
            if not signature or signature != files[first].index[key]:
                conflicts.add(key)
    return owners, shared, conflicts


class MultiFeed(ShopeeFeedCollector):
    def __init__(self, settings, mode, shadow=False):
        super().__init__("", settings.search_queries, min_rating=settings.shopee_min_rating)
        self.cache = Cache(settings)
        self.routes = Routes(settings, mode, shadow=shadow)
        self.policy = settings.collection
        self.previous = {}
        self.memo = None
        self.checkpoint = None

    def close(self):
        self.cache.close()

    def current(self, stamp):
        return 0 <= (datetime.now(timezone.utc) - stamp).total_seconds() < self.cache.age

    def veto(self, key):
        if not key:
            return
        if key in self.rejections:
            return
        if len(self.rejections) >= 10000 or len(key) > 8192:
            self.partial = True
            return
        self.rejections[key] = Product(self.source, key, "", "", 0)

    def candidates(self, files, owners, shared, conflicts):
        from shopee_diagnostic import header

        compared = {}
        seen = set()
        for name, snap in sorted(files.items()):
            start = self.budget.clock()
            for n, data in enumerate(rows(snap.file, self.budget), 1):
                raw, key = identity(data)
                if not raw:
                    continue
                if key in conflicts:
                    self.veto(raw)
                    values = {k: sha256(v.strip().encode()).digest()[:16] for k, v in data.items() if v.strip()}
                    if key not in compared:
                        if len(compared) < 4096 and len(values) <= 64:
                            compared[key] = (values, set())
                        else:
                            self.fields_limited = True
                        continue
                    original, counted = compared[key]
                    for k in original.keys() | values.keys():
                        if original.get(k) != values.get(k) and k not in counted:
                            label = header(k, 0)
                            self.fields[label if label == k else "outros"] += 1
                            counted.add(k)
                    continue
                if name != owners[key] or key in seen:
                    continue
                seen.add(key)
                origins = shared.get(key, [name])
                with _normalize_item(self.source, n):
                    common = _shopee_rejection(data, [], self.min_rating)
                    if not _brl(data):
                        common = "moeda diferente de BRL"
                    routes, reason = self.routes.classify(data, common, self.queries)
                    if reason:
                        if common or reason == "exclusão global":
                            self.veto(raw)
                        self.drops[reason] += 1
                        continue
                    p = _shopee_product(data, [], self.min_rating)
                    if not p:
                        continue
                    p.enrichment.update(routes=routes, catalogs=[
                        {"part": src, "observed": files[src].stamp.isoformat()} for src in origins])
                    quality = evaluate(p, self.routes.settings)
                    rank = (self.routes.shadow and routes == ["achadinhos"],
                            not p.is_valid() or bool(quality.conflicts),
                            -quality.score, -quality.relevance, p.dedupe_key)
                    for src in origins:
                        self.cache.report[src]["candidates"] += 1
                    self.last_stats["candidatos"] += 1
                    yield rank, key, p
            self.cache.report[name]["seconds"] += round(self.budget.clock() - start, 4)

    @bounded
    def collect(self):
        self.planner.metrics["feed"] += 1
        files = self.cache.cycle(self.budget, self.checkpoint)
        report = self.cache.report
        capacity = max(0, self.budget.policy.products - len(self.budget.keys))
        versions = (capacity, tuple((s.digest, s.stamp) for s in files.values()))
        if self.memo and self.memo[0] == versions and all(r["state"] == "unchanged" for r in report.values()):
            for name, count in self.memo[2].items():
                report[name]["candidates"] = count
            self.budget.truncated |= bool(self.last_stats["fora_do_corte"])
            return [replace(p, cached=True) for p in self.memo[1] if self.current(p.fetched_at)
                    and self.budget.accept(p.external_id)]
        self.memo = None
        self.fields = Counter()
        self.fields_limited = False
        self.rejections = {}
        self.last_stats = Counter()
        self.drops.clear()
        for counts in self.routes.funnel.values():
            counts.clear()
        self.partial = any(i["state"] not in ("unchanged", "updated") for i in report.values())
        owners, shared, conflicts = consolidate(files, self.budget)
        self.rows_read = sum(s.count for s in files.values())
        self.last_stats.update(lidas=self.rows_read, unicos=len(owners), conflitos=len(conflicts),
                               duplicados=sum(s.identified for s in files.values()) - len(owners))
        selected = nsmallest(max(1, capacity), self.candidates(files, owners, shared, conflicts),
                             key=lambda entry: entry[0])[:capacity]
        self.budget.check()
        if self.checkpoint:
            self.previous = json.loads(self.checkpoint.get_kv("shopee:selection") or "{}")
        products, manifest = [], {}
        for _, key, p in selected:
            sources = shared.get(key, [owners[key]])
            stamp = min(files[s].stamp for s in sources)
            failed = all("reason" in report[s] for s in sources)
            cached = any(report[s]["cache"] for s in sources)
            signature = files[owners[key]].index[key].hex()
            prior = self.previous.get(key.hex())
            if prior and prior[0] == signature:
                stamp = min(stamp, datetime.fromisoformat(prior[1]))
                cached = True
            manifest[key.hex()] = (signature, stamp.isoformat())
            if self.current(stamp) and self.budget.accept(p.external_id):
                products.append(replace(p, fetched_at=stamp, cached=cached, refresh_failed=failed))
        self.budget.check()
        if not self.partial:
            self.previous = manifest
            if self.checkpoint:
                self.checkpoint.set_kv("shopee:selection", json.dumps(manifest))
        self.last_stats["aceitos"] = len(products)
        self.last_stats["vencidos"] = len(selected) - len(products)
        self.last_stats["fora_do_corte"] = self.last_stats["candidatos"] - len(selected)
        self.budget.truncated |= bool(self.last_stats["fora_do_corte"])
        if not self.partial:
            self.memo = versions, products, {k: v["candidates"] for k, v in report.items()}
        return products
