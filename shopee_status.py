"""Inspeção isolada de transporte e candidatos. Não inicializa canais ou armazenamento."""
import json
import sys
import time
from dataclasses import replace

from collection_budget import Exhausted
from config import Settings
from shopee_multi import MultiFeed
from shopee_sources import Sources


def inspect_sources(source):
    start = time.monotonic()
    error = None
    try:
        products = source.collect()
    except Exhausted:
        error = "orçamento de tempo ou requisições"
        products = []
    reports = source.cache.report
    healthy = sum(r["state"] in ("updated", "unchanged") for r in reports.values())
    for name, report in reports.items():
        report["selected"] = sum(any(x["part"] == name for x in p.enrichment["catalogs"]) for p in products)
        report["seconds"] = round(report["seconds"], 4)
    status = "failed" if error or not healthy else "partial" if source.partial else "complete"
    return dict(status=status, error=error, sources=reports, stats=source.last_stats,
                conflicts_by_field=source.fields, field_sample_limited=source.fields_limited,
                seconds=round(time.monotonic() - start, 4), selection="candidatos antes da admissão")


def run():
    try:
        cfg = Settings.from_env(read_only=True)
        if not cfg.shopee_sources.configured and cfg.shopee_feed_url:
            feeds = json.dumps([{"id": "legacy", "url": cfg.shopee_feed_url}])
            cfg = replace(cfg, shopee_sources=Sources.parse({"SHOPEE_FEEDS": feeds}))
        if not cfg.shopee_enabled or cfg.validate(dry_run=True):
            raise ValueError
        source = MultiFeed(cfg, "hibrido")
        try:
            result = inspect_sources(source)
        finally:
            source.close()
    except (OSError, ValueError, RuntimeError, OverflowError):
        result = {"status": "failed", "error": "Verifique a configuração e os limites locais."}
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(payload.encode("utf-8"))
    else:
        sys.stdout.write(payload)
    return {"complete": 0, "partial": 1, "failed": 2}[result["status"]]
