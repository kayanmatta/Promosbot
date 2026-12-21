"""V23 orchestration: Pega Oferta adapters, KW policy and delivery queue.

Only independent, freshly authenticated marketplace data can supply commercial
fields. Received messages are discovery hints, never prices, stock or coupons.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import http.client
import re
import time
from urllib.parse import urlsplit
from urllib.request import Request
from xml.etree.ElementTree import ParseError

from affiliate import AffiliateLinkBuilder, Link
from collection_budget import Budget, Exhausted, active
from collectors import _product_from_item
from commercial import Availability, instant
from kw_ml_bridge import account_check, affiliate_check, original_identity
from kw_pega import CHANNEL, product_url, request_once, resolve, rss_posts, safe_url, telegram_posts
from kw_radar_intake import RadarIntake
from kw_pega_local import configured as pega_configured, source_id as pega_id, read as read_pega, fetch as fetch_pega, catalog_hint
from shopee_curation import policy
from tools.global_catalog import classify, OUT, PRIORITY
from tools.shopee_api_lab import signature
from utils import HttpError, fetch_json, open_url, normalize
from mercadolivre_auth import MlAuthError

KEY = "kw:v23:status"
MAX_AGE = timedelta(minutes=30)
MARKETS = {"amazon", "mercadolivre", "shopee"}
SAFE_ERRORS = (OSError, ValueError, TypeError, KeyError, HttpError, ParseError, RecursionError, AttributeError, MlAuthError, ArithmeticError, http.client.HTTPException)


def source_ids(settings):
    return ({f"telegram-public:{name.lower()}" for name in settings.v23_telegram_channels}
            | {"rss:" + sha256(url.encode()).hexdigest() for url in settings.v23_rss_urls}
            | ({pega_id(settings)} if pega_configured(settings) else set()))


def config_errors(settings):
    errors = []
    if not settings.v23_enabled:
        return errors
    if (len(settings.v23_telegram_channels) > 10 or
            any(not CHANNEL.fullmatch(c) for c in settings.v23_telegram_channels)):
        errors.append("KW_V23_TELEGRAM_CHANNELS inválido (até 10 nomes públicos autorizados)")
    if settings.v23_pega_token and not pega_configured(settings):
        errors.append("KW_V23_PEGA_TOKEN ou KW_V23_PEGA_PORT inválido (token po_live_ e porta local)")
    if len(settings.v23_rss_urls) > 10:
        errors.append("KW_V23_RSS_URLS excede 10 fontes")
    for url in (*settings.v23_rss_urls, settings.v23_ml_converter_url, settings.v23_ml_verified_url,
                settings.v23_shopee_verified_url):
        if url:
            try:
                safe_url(url)
            except ValueError:
                errors.append("URL V23 inválida (HTTPS sem credenciais ou fragmento)")
    if bool(settings.v23_ml_verified_url) != bool(settings.v23_ml_verified_token):
        errors.append("Catálogo ML V23 exige URL e token do provedor autorizado")
    if settings.v23_ml_verified_url:
        try:
            if safe_url(settings.v23_ml_verified_url).query:
                errors.append("Catálogo ML V23 exige URL sem query")
        except ValueError:
            pass
    if bool(settings.v23_ml_converter_url) != bool(settings.v23_ml_converter_token):
        errors.append("Conversor ML V23 exige URL e token do provedor autorizado")
    if settings.v23_ml_converter_url:
        try:
            account_check(settings.ml_matt_word, settings.ml_matt_tool)
        except ValueError:
            errors.append("Conversor ML V23 exige etiqueta e matt_tool válidos")
    if not settings.require_affiliate or settings.admission_mode != "active":
        errors.append("V23 exige REQUIRE_AFFILIATE=true e ADMISSION_MODE=active")
    if settings.v23_shopee_verified_url and (not settings.shopee_api_enabled or not settings.v23_shopee_app
                                            or not settings.v23_shopee_secret):
        errors.append("Shopee V23 exige fonte API verificada e credenciais Open API")
    return errors


def safe_product(product):
    try:
        return product.is_valid()
    except SAFE_ERRORS:
        return False


def ml_evidence(product, now):
    """Evidence-only gate: normal-price observations still build the price history."""
    try:
        if (product.source != "mercadolivre" or not product.is_valid() or not product.seller
                or product.cached or product.refresh_failed
                or not now-MAX_AGE <= product.fetched_at <= now
                or product.identity.get("condition") != "new"):
            return False
        target = product_url(product.url)
        stock = product.availability
        return bool(target and target[:2] == (product.source, product.external_id)
                    and not urlsplit(target[2]).query and stock
                    and stock.state in ("available", "limited") and stock.confidence == "verified"
                    and instant(stock.checked_at) == product.fetched_at and not stock.variant
                    and (not stock.expires or instant(stock.expires) > now))
    except SAFE_ERRORS:
        return False


def gate(product, settings, now):
    if (not product.is_valid() or product.cached or product.refresh_failed
            or not now-MAX_AGE <= product.fetched_at <= now
            or normalize(str(product.identity.get("condition", ""))) not in ("new", "novo")
            or not product.availability or product.availability.state not in ("available", "limited")):
        return "condicao_estoque_ou_atualidade"
    if product.source == "mercadolivre" and not ml_evidence(product, now):
        return "ml_evidencia_insuficiente"
    category, _ = classify({"title": product.title}, product.commercial_family.role)
    if category == OUT:
        return "fora_global"
    veto = policy("shopee", category, product.title)
    if veto:
        return veto
    if PRIORITY[category] == "otimo_preco":
        # Do not degrade the user's minimum discount. Admission additionally
        # requires favourable independent price evidence for promotions.
        if not product.has_discount or product.discount_pct < settings.min_discount_pct:
            return "sem_otimo_preco"
    return None


def ml_item(identity, referenced_url, auth, *, fetch=fetch_json, now=None):
    if not re.fullmatch(r"MLB\d{1,20}", identity):
        return None
    # Do not turn a catalog family, seller selector or variant into a guessed listing.
    if urlsplit(referenced_url).query:
        return None
    headers = auth.header()
    if not headers or not headers.get("Authorization"):
        return None
    item = fetch("https://api.mercadolibre.com/items/" + identity, headers, retries=1)
    if (not isinstance(item, dict) or item.get("id") != identity or item.get("condition") != "new"
            or item.get("status") != "active" or type(item.get("available_quantity")) is not int
            or item["available_quantity"] <= 0 or item.get("currency_id") != "BRL"
            or item.get("variations") != []
            or type(item.get("seller_id")) is not int or item["seller_id"] <= 0):
        return None
    product = _product_from_item("mercadolivre", item, "id", "title", "permalink", "price",
                                 "original_price", "thumbnail")
    if (not product or not product_url(product.url) or urlsplit(product_url(product.url)[2]).query
            or original_identity(product.url) != (identity, "listing")):
        return None
    product.identity = {"condition": "new"}
    names = {"BRAND":"brand", "MODEL":"model", "GTIN":"gtin", "COLOR":"color", "SIZE":"size",
             "VOLTAGE":"voltage", "RAM_MEMORY":"ram", "INTERNAL_MEMORY":"capacity",
             "CONNECTIVITY":"interface", "CONNECTIVITY_TYPE":"interface"}
    for field in item.get("attributes") or []:
        if isinstance(field, dict) and field.get("id") in names and isinstance(field.get("value_name"), str):
            product.identity[names[field["id"]]] = field["value_name"]
    product.fetched_at = now or datetime.now(timezone.utc)
    product.availability = Availability("available", "mercadolivre", checked_at=product.fetched_at.isoformat(),
                                        confidence="verified")
    if type(item.get("seller_id")) is int and item["seller_id"] > 0:
        product.seller = str(item["seller_id"])
    return product


def collect_signals(store, settings, ml_auth, *, now=None, request=request_once, lookup=ml_item,
                    resolver=resolve, catalog_products=(), pega_transport=fetch_pega):
    """Automatic polling; a failed source doesn't authorize stale promotions."""
    clock_fixed = now is not None
    now = now or datetime.now(timezone.utc)
    counts = Counter()
    products = {}
    sources = source_ids(settings)
    radar = RadarIntake(store, sources)
    budget = Budget(settings.collection)
    context = active.set(budget)
    seen = set()
    catalog = {}
    for product in catalog_products:
        if product.source not in MARKETS or not safe_product(product):
            continue
        try:
            target = product_url(product.url)
            if target:
                catalog.setdefault(target[:2], []).append(product)
        except SAFE_ERRORS:
            continue
    entries = ([("telegram-public:" + c.lower(), f"https://t.me/s/{c}", c)
                for c in settings.v23_telegram_channels]
               + [("rss:" + sha256(u.encode()).hexdigest(), u, "") for u in settings.v23_rss_urls])
    if pega_configured(settings):
        # The already-running local Pega instance is a read-only discovery source.
        entries.append((pega_id(settings), None, ""))
    try:
        # Rotate starting source each cycle so a busy first source cannot starve the others.
        if entries:
            offset = int(store.get_kv("kw:v23:rotation") or "0") % len(entries)
            entries = entries[offset:] + entries[:offset]
            store.set_kv("kw:v23:rotation", str((offset + 1) % len(entries)))
        for source, url, channel in entries:
            try:
                local = url is None
                if local:
                    # Take the observation clock after the local response to avoid
                    # dropping an offer created just as the cycle began.
                    posts, pega_counts = read_pega(settings, min(budget.end, time.monotonic()+10),
                                                    now if clock_fixed else None, transport=pega_transport)
                    stamp = now if clock_fixed else datetime.now(timezone.utc)
                    counts.update(pega_counts)
                    if pega_counts.get("pega_errors"):
                        counts["source_errors"] += 1
                        continue
                else:
                    status, _, raw = request(url, min(budget.end, time.monotonic() + 20))
                    if status != 200:
                        counts["source_errors"] += 1
                        continue
                    posts = telegram_posts(raw.decode("utf-8", "replace"), channel) if channel else rss_posts(raw)
                    stamp = now
                counts["sources_ok"] += 1
                for post in reversed(posts):
                    if not stamp-MAX_AGE <= post.observed <= stamp:
                        continue
                    for raw_url in post.urls:
                        if raw_url in seen:
                            continue
                        seen.add(raw_url)
                        counts["signals"] += 1
                        try:
                            # An exact catalog family is stored as a non-commercial hint.
                            # Never submit its MLB ID to the listing API.
                            family = catalog_hint(raw_url)
                            if family:
                                event = post.event + ":" + sha256(family.encode()).hexdigest()
                                added = radar.ingest(source, event, family, post.observed, stamp)
                                counts["new_signals"] += added
                                counts["ml_catalog_only"] += 1
                                if local:
                                    counts["pega_new_signals"] += added
                                    counts["pega_catalog_only"] += 1
                                continue
                            target = resolver(raw_url, request=request)
                            if not target:
                                counts["unresolved"] += 1
                                continue
                            market, identity, clean = target
                            event = post.event + ":" + sha256(clean.encode()).hexdigest()
                            added = radar.ingest(source, event, clean, post.observed, stamp)
                            counts["new_signals"] += added
                            if local:
                                counts["pega_new_signals"] += added
                                counts["pega_resolved_" + market] += 1
                            counts["resolved"] += 1
                            counts["resolved_" + market] += 1
                            matches = catalog.get((market,identity), [])
                            if len(matches) == 1 and not gate(matches[0], settings, stamp):
                                counts["matched_catalog"] += 1
                            if market == "mercadolivre" and ml_auth and identity not in products:
                                try:
                                    product = lookup(identity, clean, ml_auth)
                                except HttpError as exc:
                                    if exc.status in (401, 403, 429):
                                        ml_auth = None
                                        counts["ml_access_paused"] += 1
                                    raise
                                except MlAuthError:
                                    ml_auth = None
                                    counts["ml_access_paused"] += 1
                                    raise
                                if product and product.source == market and product.external_id == identity:
                                    products[identity] = product
                                    counts["verified"] += 1
                        except Exhausted:
                            raise
                        except SAFE_ERRORS:
                            counts["unresolved"] += 1
            except Exhausted:
                counts["budget_exhausted"] += 1
                break
            except SAFE_ERRORS:
                counts["source_errors"] += 1
                if url is None:
                    counts["pega_errors"] += 1
    finally:
        active.reset(context)
    return list(products.values()), dict(counts)


def post_json(url, body, headers, *, timeout=12):
    safe_url(url)
    req = Request(url, body, {"Content-Type":"application/json", **headers}, method="POST")
    return json.loads(open_url(req, timeout=timeout, retries=1, max_bytes=1_000_000,
                               retry_ambiguous=False))


class ShopeeLinks:
    """Pega gerarLinkCurtoShopee, port; reuse admin's shared hourly budget."""
    def __init__(self, app, secret, *, send=post_json, reserve_call=None):
        self.app, self.secret, self.send = app, secret, send
        self.reserve_call = reserve_call or self._reserve
        self.cache = {}
        self.next_request = 0.0

    @staticmethod
    def _reserve():
        import os
        from config import ROOT, load_dotenv
        from admin.adaptive import exclusive, hourly
        from admin.catalog import Catalog
        from admin.discovery import reserve
        env = dict(os.environ)
        load_dotenv(ROOT / ".env", env, read_only=True)
        catalog = Catalog()
        # Held by caller via context manager across the actual signed request.
        return _ShopeeReservation(catalog, exclusive, reserve, hourly(env))

    def call(self, query):
        if not re.fullmatch(r"\d+", self.app) or not self.secret:
            return {}
        body = json.dumps({"query":query}, separators=(",", ":"), ensure_ascii=False).encode()
        try:
            delay = self.next_request - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            with self.reserve_call():
                self.next_request = time.monotonic() + 0.51
                timestamp = int(time.time())
                authorization = f"SHA256 Credential={self.app}, Timestamp={timestamp}, Signature={signature(self.app,timestamp,body,self.secret)}"
                response = self.send("https://open-api.affiliate.shopee.com.br/graphql", body,
                                     {"Authorization":authorization})
            if isinstance(response, dict) and not response.get("errors") and isinstance(response.get("data"), dict):
                return response["data"]
        except HttpError as exc:
            if exc.status == 429:
                self._pause()
            return {}
        except Exception:
            # Fail closed on rate/credential errors or absent optional admin deps; no response/secrets logged.
            return {}
        return {}

    def _pause(self):
        if self.reserve_call != self._reserve:
            return
        try:
            from admin.catalog import Catalog
            with Catalog().db() as db:
                db.execute("INSERT INTO requests VALUES(?,?)", (time.time(), "shopee_pause"))
        except Exception:
            pass

    def verified_price(self, product):
        target = product_url(product.url)
        if not target or target[0] != "shopee":
            return False
        shop, item = target[1].split(":")
        if product.external_id not in (item, target[1]) or urlsplit(target[2]).query:
            return False
        data = self.call(f"query{{productOfferV2(shopId:{shop},itemId:{item},limit:1){{nodes{{shopId itemId priceMin priceMax productLink}}}}}}")
        try:
            nodes = data.get("productOfferV2", {}).get("nodes", [])
            row, = nodes
            return (str(row["shopId"]) == shop and str(row["itemId"]) == item
                    and product_url(row["productLink"])[:2] == target[:2]
                    and float(row["priceMin"]) == float(row["priceMax"]) == product.price)
        except (ValueError, TypeError, KeyError, AttributeError):
            return False

    def convert(self, product):
        target = product_url(product.url)
        if not target or target[0] != "shopee":
            return None
        clean = target[2]
        if clean in self.cache:
            return self.cache[clean]
        query = f"mutation{{generateShortLink(input:{{originUrl:{json.dumps(clean)},subIds:[\"kwpromos\"]}}){{shortLink}}}}"
        data = self.call(query).get("generateShortLink")
        link = data.get("shortLink") if isinstance(data, dict) else None
        if isinstance(link, str) and re.fullmatch(r"https://(?:s\.shopee\.com\.br|shope\.ee)/[A-Za-z0-9_-]{4,100}/?", link):
            self.cache[clean] = link
            return link
        return None


class _ShopeeReservation:
    def __init__(self, catalog, exclusive, reserve, limit):
        self.catalog, self.lock, self.reserve, self.limit = catalog, exclusive(catalog), reserve, limit

    def __enter__(self):
        self.lock.__enter__()
        try:
            self.reserve(self.catalog, "shopee", self.limit, 0.5)
        except BaseException:
            self.lock.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *args):
        return self.lock.__exit__(*args)


class Builder(AffiliateLinkBuilder):
    """Reuse the existing publication path, never fall back to third-party tags."""
    def __init__(self, settings, store, *, diagnostic=False, send=post_json, resolver=resolve, shopee=None, current_products=None, ml_auth=None, lookup=ml_item):
        super().__init__(settings.affiliate_templates, settings.amazon_tag, settings.ml_matt_tool,
                         settings.ml_matt_word, strict_ml=True)
        self.settings, self.store, self.diagnostic = settings, store, diagnostic
        self.send, self.resolver = send, resolver
        self.shopee = shopee
        self.ml_auth, self.lookup = ml_auth, lookup
        # Never publish a V23 item solely from the historical backlog.
        self.current = None if current_products is None else {
            (p.dedupe_key, p.url, p.fetched_at) for p in current_products if safe_product(p) and not p.cached}
        self.counts = Counter()
        self.cache = {}
        self.ml_paused = False
        self.remaining = min(settings.collection.requests, 20)
        self.budget = Budget(settings.collection)

    def convert_ml(self, product):
        s = self.settings
        if not s.v23_ml_converter_url or self.diagnostic or not self.ml_auth or self.ml_paused:
            return None
        try:
            checked = self.lookup(product.external_id, product.url, self.ml_auth)
            if (not checked or not checked.seller or checked.price != product.price
                    or checked.original_price != product.original_price
                    or product.seller != checked.seller or checked.external_id != product.external_id
                    or checked.source != product.source or checked.title != product.title
                    or checked.identity != product.identity or checked.terms != product.terms
                    or checked.promotion != product.promotion
                    or gate(checked, s, datetime.now(timezone.utc))):
                return None
            # Route contract is explicitly configurable; no invented ML API or opaque ref.
            body = json.dumps({"url":product.url,"external_id":product.external_id,
                               "account":s.ml_matt_word,"tool":s.ml_matt_tool}).encode()
            data = self.send(s.v23_ml_converter_url, body, {"Authorization":"Bearer "+s.v23_ml_converter_token})
            if not isinstance(data, dict) or data.get("external_id") != product.external_id:
                return None
            link = affiliate_check(data.get("affiliate_url"), s.ml_matt_word, s.ml_matt_tool)
            actual = self.resolver(link)
            original = product_url(product.url)
            # Require exact listing and identical variant selectors, not a catalog family.
            if actual and original and actual[:2] == original[:2] and not (
                    urlsplit(actual[2]).query or urlsplit(original[2]).query):
                return link
        except HttpError as exc:
            if exc.status in (401, 403, 429):
                self.ml_paused = True
                self.counts["ml_access_paused"] += 1
        except MlAuthError:
            self.ml_paused = True
            self.counts["ml_access_paused"] += 1
        except SAFE_ERRORS:
            pass
        return None

    def build(self, product):
        if product.source not in MARKETS:
            return super().build(product)
        now = datetime.now(timezone.utc)
        key = (product.dedupe_key, product.url, product.fetched_at)
        if self.current is not None and key not in self.current:
            self.counts["not_refreshed"] += 1
            return Link(product.url, False)
        reason = gate(product, self.settings, now)
        if reason:
            self.counts[reason] += 1
            return Link(product.url, False)
        if key in self.cache:
            return self.cache[key]
        target = product_url(product.url)
        result = Link(product.url, False)
        if target and target[0] == product.source:
            if product.source == "amazon":
                tag = self.settings.amazon_tag
                if re.fullmatch(r"[A-Za-z0-9_-]{3,64}", tag) and tag.lower() not in {"suatag-20", "pegaoferta-20"}:
                    result = Link(target[2] + "?tag=" + tag, True)
            elif self.remaining > 0 and not self.diagnostic:
                self.remaining -= 1
                if product.source == "mercadolivre" and product.external_id == target[1]:
                    token = active.set(self.budget)
                    try:
                        link = self.convert_ml(product)
                    finally:
                        active.reset(token)
                    if link:
                        result = Link(link, True)
                elif product.source == "shopee" and self.shopee:
                    token = active.set(self.budget)
                    try:
                        link = self.shopee.convert(product) if self.shopee.verified_price(product) else None
                    finally:
                        active.reset(token)
                    if link:
                        result = Link(link, True)
        self.counts["converted" if result.tracked else "awaiting_verified_link"] += 1
        self.cache[key] = result
        return result


def snapshot(store, settings, counts, report, now):
    data = {"version":23,"at":now.isoformat(),"enabled":settings.v23_enabled,
            "discovery":counts, "confirmed":report.confirmed_publications,
            "simulated":report.simulated_attempts,"pending":report.backlog,"unknown":report.uncertain_sends,
            "untracked":report.untracked_skipped,"collected":report.collected,
            "candidates":report.candidates,"selected":report.selected}
    store.set_kv(KEY, json.dumps(data))
    return data


def admin_status(path, settings):
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    result = {"version":23,"enabled":settings.v23_enabled,
              "configured":{"telegram":len(settings.v23_telegram_channels),"rss":len(settings.v23_rss_urls),
                            "pega":pega_configured(settings),
                            "ml":bool(settings.v23_ml_converter_url and
                                      (settings.v23_ml_verified_url or (settings.ml_api_enabled and
                                       (settings.ml_access_token or (settings.ml_client_id and
                                        settings.ml_client_secret and settings.ml_refresh_token))))),
                            "shopee":bool(settings.v23_shopee_verified_url and settings.shopee_api_enabled),
                            "amazon":bool(settings.amazon_tag and settings.generic_api_urls.get("amazon"))},
              "ml_status":{"api_enabled":settings.ml_api_enabled,
                           "oauth_configured":bool(settings.ml_access_token or (settings.ml_client_id and
                                settings.ml_client_secret and settings.ml_refresh_token)),
                           "catalog_configured":bool(settings.v23_ml_verified_url and settings.v23_ml_verified_token),
                           "converter_configured":bool(settings.v23_ml_converter_url and settings.v23_ml_converter_token)},
              "last_cycle":None, "ml_preview":None}
    if Path(path).is_file():
        try:
            with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True, timeout=2)) as conn:
                row = conn.execute("SELECT value FROM kv WHERE key=?", (KEY,)).fetchone()
                if row:
                    data = json.loads(row[0])
                    if data.get("version") == 23:
                        result["last_cycle"] = data
                row = conn.execute("SELECT value FROM kv WHERE key=?", ("kw:production:preview",)).fetchone()
                if row and len(row[0]) <= 500_000:
                    preview = json.loads(row[0])
                    if (isinstance(preview, dict) and preview.get("version") == "23.3"
                            and preview.get("publicacao") is False):
                        result["ml_preview"] = preview
        except (sqlite3.Error, ValueError, TypeError):
            pass
    return result
