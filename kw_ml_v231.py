"""Mercado Livre V23.1: authorised catalog adapter and independent observations.

An affiliate post or a search result is only a hint. No third-party link,
unconfirmed variant or unverified price is entered into KW's price history.
"""
from collections import Counter
from datetime import datetime, timezone
import re
from urllib.parse import urlencode, urlsplit

from collection_budget import Budget, Exhausted, active
from collectors import CollectorError, _product_from_item, bounded, _request
from commercial import attach, instant
from identity import attributes
from kw_pega import product_url, safe_url
from kw_v23 import MAX_AGE, SAFE_ERRORS, ml_evidence, ml_item
from utils import HttpError, fetch_json
from mercadolivre_auth import MlAuthError

CURSOR = "kw:v231:ml_cursor"
ML = "mercadolivre"


def provider_product(row, now):
    """Parse ONLY the explicit, authorised, listing-level provider contract."""
    try:
        if (not isinstance(row, dict) or not re.fullmatch(r"MLB\d{1,20}", row.get("id", ""))
                or row.get("currency_id") != "BRL" or row.get("condition") != "new"
                or row.get("status") != "active" or row.get("variations") != []
                or not isinstance(row.get("seller"), str) or not row["seller"].strip()):
            return None
        target = product_url(row["url"])
        if not target or target[:2] != (ML, row["id"]) or urlsplit(row["url"]).query:
            return None
        product = _product_from_item(ML, row, "id", "title", "url", "price",
                                     "original_price", "image_url")
        if not product:
            return None
        product.identity = attributes(row.get("identity"))
        if product.identity.get("condition", "new") != "new":
            return None
        product.identity["condition"] = "new"
        attach(product, row)
        product.fetched_at = instant(row["observed_at"])
        stock = product.availability
        if (not product.is_valid() or not stock or stock.confidence != "verified"
                or stock.state not in ("available", "limited") or stock.variant
                or instant(stock.checked_at) != product.fetched_at
                or not now-MAX_AGE <= product.fetched_at <= now
                or (stock.expires and instant(stock.expires) <= now)):
            return None
        # Optional commercial facts are never inferred from the title or source post.
        for name, low, high in (("rating", 0, 5), ("rating_count", 0, 10**9),
                                ("seller_reputation_pct", 0, 100)):
            value = row.get(name)
            if (type(value) in ((int,) if name == "rating_count" else (int, float))
                    and low <= value <= high):
                setattr(product, name, value)
        # Affiliate links in the catalog (even valid-looking ones) are ignored.
        return product
    except SAFE_ERRORS:
        return None


class VerifiedCatalog:
    """GET list and GET ?external_id=MLB... from an explicitly authorised provider."""
    source = ML

    def __init__(self, url, token, *, fetch=fetch_json, now=lambda: datetime.now(timezone.utc)):
        if safe_url(url).query or not token:
            raise ValueError("Catálogo ML exige URL sem query e credencial")
        self.url, self.token, self._fetch, self.now = url, token, fetch, now
        self.last_stats = {}

    def headers(self):
        return {"Authorization": "Bearer " + self.token}

    @bounded
    def collect(self):
        self.last_stats = {}
        self.rejections = {}
        try:
            rows = _request(self, self.url, self.headers())
        except SAFE_ERRORS as exc:
            raise CollectorError("Catálogo ML indisponível") from None
        if not isinstance(rows, list):
            raise CollectorError("Catálogo ML: resposta deve ser uma lista")
        products = {}
        conflicts = set()
        for row in rows:
            if self.budget.clock() >= self.budget.end or len(self.budget.keys) >= self.budget.policy.products:
                self.partial = True
                break
            product = provider_product(row, self.now())
            if not product:
                self.last_stats["sem_evidencia"] = self.last_stats.get("sem_evidencia", 0) + 1
                continue
            if not self.budget.accept(product.external_id):
                break
            previous = products.get(product.external_id)
            if previous is not None and previous != product:
                conflicts.add(product.external_id)
            products[product.external_id] = product
        self.last_stats.update(lidas=len(rows), aceitos=len(products) - len(conflicts), conflitos=len(conflicts))
        return [p for key, p in products.items() if key not in conflicts]

    def lookup(self, identity, url, _auth=None):
        if not re.fullmatch(r"MLB\d{1,20}", identity) or urlsplit(url).query:
            return None
        row = self._fetch(self.url + "?" + urlencode({"external_id": identity}), self.headers())
        product = provider_product(row, self.now())
        if product and product.external_id == identity:
            return product
        return None


def verify_search(products, settings, store, auth, *, lookup=ml_item, now=None):
    """Rotate exact listing rechecks; only the verified observation reaches history."""
    other, candidates = [], {}
    counts = Counter()
    for product in products:
        if product.source != ML:
            other.append(product)
            continue
        counts["ml_search_hints"] += 1
        try:
            target = product_url(product.url)
            if (target and target[:2] == (ML, product.external_id)
                    and not urlsplit(target[2]).query):
                candidates[product.external_id] = target[2]
        except SAFE_ERRORS:
            continue
    if not auth or not candidates:
        return other, counts
    keys = sorted(candidates)
    try:
        cursor = int(store.get_kv(CURSOR) or "0") % len(keys)
    except ValueError:
        cursor = 0
    budget = Budget(settings.collection)
    token = active.set(budget)
    attempted = 0
    try:
        for key in keys[cursor:]+keys[:cursor]:
            if attempted >= min(settings.collection.requests, 20):
                break
            budget.check()
            counts["ml_rechecks"] += 1
            attempted += 1
            try:
                checked = lookup(key, candidates[key], auth)
                if (checked and checked.source == ML and checked.external_id == key
                        and ml_evidence(checked, now or datetime.now(timezone.utc))):
                    other.append(checked)
                    counts["ml_verified"] += 1
                else:
                    counts["ml_without_evidence"] += 1
            except Exhausted:
                raise
            except HttpError as exc:
                counts["ml_lookup_errors"] += 1
                if exc.status in (401, 403, 429):
                    counts["ml_access_paused"] += 1
                    break
            except MlAuthError:
                counts["ml_lookup_errors"] += 1
                counts["ml_access_paused"] += 1
                break
            except SAFE_ERRORS:
                counts["ml_lookup_errors"] += 1
    except Exhausted:
        counts["ml_budget_exhausted"] += 1
    finally:
        active.reset(token)
        store.set_kv(CURSOR, str((cursor + attempted) % len(keys)))
    return other, counts


def merge_verified(products, settings, now):
    """Deduplicate independent observations; contradictory simultaneous facts are unusable."""
    other, latest, conflicts = [], {}, set()
    counts = Counter()
    for product in products:
        if product.source != ML:
            other.append(product)
            continue
        try:
            if not ml_evidence(product, now):
                counts["ml_without_evidence"] += 1
                continue
            key = product.external_id
            previous = latest.get(key)
            if previous is None or previous.fetched_at < product.fetched_at:
                latest[key] = product
                conflicts.discard(key)
            elif previous.fetched_at == product.fetched_at and previous != product:
                conflicts.add(key)
        except SAFE_ERRORS:
            counts["ml_without_evidence"] += 1
    counts["ml_conflicts"] = len(conflicts)
    return other + [p for key, p in latest.items() if key not in conflicts], counts


def status(settings):
    """Offline flags only; approved application is not an authorised commercial grant."""
    from kw_pega_local import configured as pega_configured
    configured = bool(settings.v23_ml_verified_url and settings.v23_ml_verified_token)
    credentials = bool(settings.ml_access_token or (settings.ml_client_id and
                        settings.ml_client_secret and settings.ml_refresh_token))
    converter = bool(settings.v23_ml_converter_url and settings.v23_ml_converter_token)
    return {"v23": settings.v23_enabled, "api_enabled": settings.ml_api_enabled,
            "oauth_configured": credentials, "catalog_configured": configured,
            "converter_configured": converter,
            "signals_configured": bool(settings.v23_telegram_channels or settings.v23_rss_urls or pega_configured(settings)),
            "pega_configured": pega_configured(settings),
            "collection_configured": configured or (settings.ml_api_enabled and credentials),
            "publication_configured": bool(settings.v23_enabled and converter and
                (configured or (settings.ml_api_enabled and credentials))),
            "live_verified": False}


if __name__ == "__main__":
    import json
    from config import Settings
    print(json.dumps(status(Settings.from_env(read_only=True)), ensure_ascii=False))
