"""Read-only loopback integration with Pega Oferta's GET /api/v1/ofertas.

Only dated marketplace URL hints are consumed. Pega prices, texts, photos and
affiliate attestations are not evidence for KW's commercial pipeline.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import http.client
import json
import re
import time

from collection_budget import active
from commercial import instant
from kw_pega import HOSTS, MARKET_HOSTS, Signal, product_url, safe_url, strip_tracking
from kw_ml_bridge import original_identity
from limits import bounded_read, remaining

PATH = "/api/v1/ofertas"
MAX_ROWS = 50  # actual Pega route uses LIMIT 50
MAX_BYTES = 2 * 1024 * 1024
MAX_AGE = timedelta(minutes=30)
TOKEN = re.compile(r"po_live_[0-9a-f]{48}")
LIVE_STATES = {"nova", "aprovada", "enviada"}


def configured(settings):
    return bool(settings.v23_enabled and settings.v23_pega_token and
                TOKEN.fullmatch(settings.v23_pega_token) and
                type(settings.v23_pega_port) is int and 1 <= settings.v23_pega_port <= 65535)


def source_id(settings):
    return "pega:local:" + str(settings.v23_pega_port)


def fetch(port, token, deadline):
    """Only numeric IPv4 loopback, a fixed path and GET; no proxies or redirects."""
    if not TOKEN.fullmatch(token) or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid_pega_configuration")
    budget = active.get()
    if budget:
        budget.request()
        deadline = min(deadline, budget.end)
    connection = http.client.HTTPConnection("127.0.0.1", port,
                                            timeout=min(8, remaining(deadline)))
    try:
        connection.request("GET", PATH, headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Connection": "close",
            "User-Agent": "KW-PROMOS/23.2",
        })
        with connection.getresponse() as response:
            # Never read error bodies (may contain credentials); never follow Location.
            if response.status != 200:
                return response.status, b""
            if response.getheader("Content-Encoding", "identity") != "identity":
                raise ValueError("unsupported_encoding")
            return response.status, bounded_read(response, MAX_BYTES, deadline)
    finally:
        connection.close()


def catalog_hint(url):
    """ML catalog family is only a Radar hint, never a listing or a price."""
    try:
        p = safe_url(url, HOSTS)
        if "/p/" not in p.path:
            return None
        clean = strip_tracking(url)
        _, kind = original_identity(clean)
        return clean if kind == "catalog" else None
    except (ValueError, TypeError):
        return None


def market_hint(value):
    try:
        if not isinstance(value, str) or len(value) > 1200:
            return None
        safe_url(value, MARKET_HOSTS)
        return value
    except (ValueError, TypeError):
        return None


def direct_target(url):
    try:
        return product_url(url)
    except (ValueError, TypeError):
        return None


def parse(raw, now):
    """Match the installed Pega v1 GET response: {"ofertas": [...]}."""
    if len(raw) > MAX_BYTES:
        raise ValueError("pega_response_too_large")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("ofertas"), list):
        raise ValueError("invalid_pega_response")
    rows = data["ofertas"]
    if len(rows) > MAX_ROWS:
        raise ValueError("pega_batch_limit")
    counts = Counter(pega_received=len(rows))
    posts = {}
    for row in rows:
        if (not isinstance(row, dict) or type(row.get("exemplo")) is not int
                or row["exemplo"] != 0 or not isinstance(row.get("status"), str) or row["status"] not in LIVE_STATES
                or not isinstance(row.get("id"), str) or not 1 <= len(row["id"]) <= 128):
            counts["pega_ignored"] += 1
            continue
        try:
            stamp = instant(row.get("criado_em"))
        except (ValueError, TypeError):
            counts["pega_invalid_date"] += 1
            continue
        if not now-MAX_AGE <= stamp <= now:
            counts["pega_outside_window"] += 1
            continue
        counts["pega_recent"] += 1
        # Original is preferred. Some Pega sources store aggregator URLs;
        # their converted marketplace link may be used ONLY as a discovery hint.
        original = market_hint(row.get("url_original"))
        alternative = market_hint(row.get("url_afiliado"))
        url = original or alternative
        if original and alternative and catalog_hint(original):
            # The candidate is independently verified later, not equated with
            # the family or its captured price. Prefer a concrete ML listing.
            actual = direct_target(alternative)
            if actual and actual[0] == "mercadolivre":
                url = alternative
        if not url:
            counts["pega_no_market_url"] += 1
            continue
        if url != original:
            counts["pega_fallback_hints"] += 1
        try:
            event = sha256(row["id"].encode()).hexdigest()
        except UnicodeError:
            counts["pega_ignored"] += 1
            continue
        # Conflicting duplicate event IDs are discarded rather than guessed.
        signal = Signal(event, stamp, (url,))
        if event in posts and posts[event] != signal:
            posts[event] = None
            counts["pega_conflicts"] += 1
        elif event not in posts:
            posts[event] = signal
    signals = sorted((post for post in posts.values() if post), key=lambda p: p.observed)
    counts["pega_usable_hints"] = len(signals)
    return signals, counts


def read(settings, deadline, now, *, transport=fetch):
    status, raw = transport(settings.v23_pega_port, settings.v23_pega_token, deadline)
    if status != 200:
        return [], Counter({"pega_http_status": status, "pega_errors": 1})
    return parse(raw, now or datetime.now(timezone.utc))


def probe(settings, *, transport=fetch, now=None):
    """A real loopback read on the operator PC; no external lookups or real DB."""
    if not configured(settings):
        return {"state": "not_configured", "publication": False}
    try:
        posts, counts = read(settings, time.monotonic()+10, now,
                             transport=transport)
        for post in posts:
            url = post.urls[0]
            target = direct_target(url)
            if target:
                counts["direct_"+target[0]] += 1
            elif catalog_hint(url):
                counts["ml_catalog_family"] += 1
            else:
                counts["needs_resolution"] += 1
        return {"state": "error" if counts.get("pega_errors") else "ok",
                "publication": False, **counts}
    except (OSError, ValueError, TypeError, http.client.HTTPException, RecursionError):
        return {"state": "error", "publication": False, "pega_errors": 1}


if __name__ == "__main__":
    from config import Settings
    result = probe(Settings.from_env(read_only=True))
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["state"] == "ok" else 2)
