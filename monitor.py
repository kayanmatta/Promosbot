"""Indicadores agregados, sem payloads ou identificadores externos."""
import hashlib
import json
import logging
from datetime import datetime

logger = logging.getLogger("promos")


def label(name):
    return hashlib.sha256(name.encode()).hexdigest()[:12]


def outcome(good, bad):
    return ("partial" if good else "failed") if bad else ("ok" if good else "idle")


def observe(store, report, sources, now, duration, threshold, notify):
    state = json.loads(store.get_kv("monitor") or "{}")
    stamp = int(now.timestamp())
    pending, oldest, unknown = store.conn.execute("""
        SELECT COUNT(CASE WHEN state!='UNKNOWN' THEN 1 END),
               MIN(CASE WHEN state!='UNKNOWN' THEN created_at END),
               COUNT(CASE WHEN state='UNKNOWN' THEN 1 END)
        FROM delivery_queue WHERE state IN ('PENDING','PROCESSING','RETRY','UNKNOWN')
    """).fetchone()
    age = max(0, int((now - datetime.fromisoformat(oldest)).total_seconds())) if oldest else 0
    issues = set()
    for key, info in sources.items():
        if info["status"] != "ok":
            issues.add("fonte-" + key)
    for key, counts in report.destinations.items():
        if counts["failed"] or counts["unknown"] or counts["format"]:
            issues.add("destino-" + key)
    if unknown:
        issues.add("incertas")
    if age >= 3600 or pending >= 100:
        issues.add("fila")
    if report.processing_errors:
        issues.add("processamento")
    if not report.collected:
        issues.add("coleta-vazia")
    if not report.posted and (pending or report.selected or report.processing_errors or unknown):
        issues.add("sem-publicacao")

    bad = sum(info["status"] != "ok" for info in sources.values())
    good = sum(info["status"] != "failed" for info in sources.values())
    metrics = dict(at=stamp, seconds=round(duration, 3), sources=sources,
                   collection=outcome(good, bad), publication=outcome(
                       report.posted, report.failed_sends + report.uncertain_sends + report.processing_errors),
                   pending=pending, oldest_seconds=age, unknown=unknown, **vars(report))
    history = state.get("history", [])[-95:] + [metrics]
    logger.info("Indicadores %s", json.dumps(metrics))
    previous = state.get("issues", {})
    active = {}
    for key in issues:
        count = previous.get(key, 0) + 1
        active[key] = count
    # Ausência de tentativa não comprova recuperação do destino.
    for key in previous:
        if key.startswith("destino-") and key not in active:
            counts = report.destinations.get(key[8:])
            if counts is not None and not counts["sent"]:
                active[key] = previous[key]
    due = sorted(k for k, n in active.items() if n >= threshold or k == "incertas")
    sent = state.get("sent", [])
    changed = due != sent
    last = state.get("last", -3600)
    attempts = state.get("attempts", 0)
    if stamp - last >= 3600:
        attempts = 0
    if (changed or due) and stamp - last >= 300 and attempts < 3 and (
            changed or attempts or stamp - last >= 3600):
        recovered = sorted(set(sent) - set(due))
        message = "Falhas: " + ", ".join(due[:30]) + " | Recuperadas: " + ", ".join(recovered[:30])
        last = stamp
        try:
            ok = notify(message)
        except (OSError, ValueError, RuntimeError):
            ok = False
        if ok:
            sent, attempts = due, 0
        else:
            attempts += 1
            logger.warning("Alerta sem confirmação")
    store.set_kv("monitor", json.dumps(dict(history=history, issues=active, sent=sent,
                                           attempts=attempts, last=last)))
    return metrics
