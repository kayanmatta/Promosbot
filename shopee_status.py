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
    status = "failed" if error or not healthy else "partial" if source.operational_partial else "complete"
    reasons = []
    if healthy < len(reports):
        reasons.append("source")
    if source.fields_limited:
        reasons.append("comparison_limit")
    if source.veto_limited:
        reasons.append("veto_limit")
    return dict(status=status, error=error, sources=reports, stats=source.last_stats,
                operational_issues=reasons,
                candidate_limit_reached=bool(source.last_stats["fora_do_corte"]), admission_evaluated=False,
                differences_by_reason=source.comparison.info,
                conflicts_by_field=source.fields, field_sample_limited=source.fields_limited,
                seconds=round(time.monotonic() - start, 4), selection="candidatos antes da admissão")


def run():
    try:
        cfg = Settings.from_env(read_only=True)
        if not cfg.shopee_sources.configured and cfg.shopee_feed_url:
            feeds = json.dumps([{"id": "legacy", "url": cfg.shopee_feed_url}])
            legacy = Sources.parse({"SHOPEE_FEEDS": feeds})
            cfg = replace(cfg, shopee_sources=replace(cfg.shopee_sources, parts=legacy.parts, configured=True))
        if (not cfg.shopee_enabled or cfg.downloads.errors() or cfg.collection.errors()
                or not 0 <= cfg.shopee_min_rating <= 5):
            raise ValueError
        source = MultiFeed(cfg, "hibrido")
        try:
            result = inspect_sources(source)
        finally:
            source.close()
    except (OSError, ValueError, RuntimeError, OverflowError, TypeError, KeyError):
        result = {"status": "failed", "error": "Verifique a configuração e os limites locais."}
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(payload.encode("utf-8"))
    else:
        sys.stdout.write(payload)
    return {"complete": 0, "partial": 1, "failed": 2}[result["status"]]
