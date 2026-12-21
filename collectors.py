"""Coletores. Cada um devolve produtos ou lança CollectorError; o ciclo isola falhas por fonte."""
from __future__ import annotations

import csv
import gzip
from hashlib import sha256
from datetime import datetime
import http.client
import io
import logging
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from functools import wraps
from commercial import Availability, attach
from discovery import Planner
from identity import attributes
from shopee_evidence import enrich
from collection_budget import Budget, Exhausted, Policy, active
from typing import Any, Callable

from mercadolivre_auth import MlAuthError
from limits import ContentTooLarge, InvalidContent, feed_content
from outbound import BlockedRedirect, BlockedURL
from models import Product
from utils import HttpError, fetch_bytes, fetch_json, normalize, parse_brl

logger = logging.getLogger(__name__)


class CollectorError(RuntimeError):
    def __init__(self, *args, reason=None, status=None):
        super().__init__(*args)
        self.reason = reason
        self.status = status


FETCH_ERRORS = (HttpError, OSError, EOFError, ValueError, csv.Error, ET.ParseError, http.client.HTTPException, zlib.error)


@contextmanager
def _normalize_item(source: str, index: int):
    """Restrito à conversão de uma linha, sem operações de rede ou banco."""
    try:
        yield
    except CollectorError:
        raise
    except (ValueError, TypeError, AttributeError, LookupError, ArithmeticError, RuntimeError) as exc:
        logger.warning("Normalização fonte=%s item=%d erro=%s", source, index, type(exc).__name__)


def bounded(method):
    @wraps(method)
    def collect(self, *, budget=None):
        policy = getattr(self, "policy", Policy())
        budget = budget or Budget(policy, getattr(self, "timer", time.monotonic),
                                  getattr(self, "_sleep", time.sleep))
        budget.policy = replace(budget.policy, interval=max(budget.policy.interval, getattr(self, "pause", 0)))
        self.budget = budget
        if not hasattr(self, "planner"):
            self.planner = Planner(self.source)
        self.planner.begin()
        self.partial = False
        budget.resume = max(budget.resume, getattr(self, "resume", 0))
        token = active.set(budget)
        try:
            result = method(self)
            self.partial |= getattr(self, "_cache_partial", False)
            unique = {}
            for product in result:
                if product.external_id not in budget.keys and not budget.accept(product.external_id):
                    break
                old = unique.get(product.dedupe_key)
                if old is None or product.fetched_at >= old.fetched_at:
                    unique[product.dedupe_key] = product
            self.partial |= budget.truncated
            return list(unique.values())
        finally:
            self.resume = budget.resume
            active.reset(token)
    return collect


def _request(collector, *args):
    budget = collector.budget
    try:
        if collector._fetch not in (fetch_json, fetch_bytes):
            budget.request()
        result = collector._fetch(*args)
        budget.check()
        return result
    except HttpError as exc:
        budget.resume = max(budget.resume, budget.clock() + exc.retry_after)
        raise


def _reject(collector, identity, *, unavailable=False):
    # Só identidade e instante. Nunca transportar o preço ou link rejeitado.
    if type(identity) in (str, int) and str(identity).strip():
        key = str(identity)
        if not collector.budget.accept(key):
            return
        collector.rejections[key] = Product(collector.source, key, "", "", 0, unavailable=unavailable)


def _bump(stats: dict[str, int] | None, key: str) -> None:
    if stats is not None:
        stats[key] = stats.get(key, 0) + 1


def _format_drops(drops: Counter) -> str:
    if not drops:
        return "nenhum"
    return ", ".join(f"{reason}: {count}" for reason, count in drops.most_common())


def excluded_word(title: str, words: list[str]) -> str | None:
    """Primeira palavra da lista de exclusão presente no título, ou None."""
    for word in words:
        if _contains_word(title, word):
            return word
    return None


def matches_queries(title: str, queries: list[str]) -> bool:
    if not queries:
        return True
    haystack = normalize(title)
    return any(all(word in haystack for word in normalize(q).split()) for q in queries)


def _photo_url(attrs: dict[str, Any]) -> str | None:
    photos = attrs.get("photos") or {}
    if isinstance(photos, dict):
        for key in ("g", "p"):
            value = photos.get(key)
            if isinstance(value, list) and value:
                return str(value[0])
            if isinstance(value, str) and value:
                return value
    images = attrs.get("images") or []
    if isinstance(images, list) and images:
        first = images[0]
        if isinstance(first, dict):
            return first.get("url") or first.get("image")
        return str(first)
    return None


# ---------------------------------------------------------------- Awin (oficial)

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


class _FeedTree(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = self.elements = 0

    def doctype(self, name, pubid, system):
        raise InvalidContent("DTD não permitido")

    def start(self, tag, attrs):
        self.depth += 1
        self.elements += 1
        if self.depth > 64 or self.elements > 250000:
            raise InvalidContent("Estrutura XML excessiva")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def parse_feed(raw: bytes) -> list[dict[str, str]]:
    """Lê feed da Awin em CSV ou XML, com ou sem gzip. Chaves sempre minúsculas."""
    raw = feed_content(raw)
    stripped = raw.removeprefix(b"\xef\xbb\xbf").lstrip()
    if stripped.startswith(b"<"):
        root = ET.fromstring(stripped, parser=ET.XMLParser(target=_FeedTree()))
        rows = []
        for element in root.iter():
            if _local(element.tag) in ("product", "item") and len(element):
                rows.append({_local(child.tag): (child.text or "").strip() for child in element})
        if not any("product_name" in row and "search_price" in row for row in rows):
            raise InvalidContent("XML sem produtos Awin")
        return rows
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text), strict=True)
    if not {"product_name", "search_price"} <= {k.strip().lower() for k in reader.fieldnames or []}:
        raise InvalidContent("Cabeçalho Awin inválido")
    return [
        {(key or "").strip().lower(): (value or "").strip() for key, value in row.items() if key is not None}
        for row in reader
    ]


def _awin_rejection(row: dict[str, str], queries: list[str]) -> str | None:
    """Motivo pelo qual a linha do feed da Awin foi descartada, ou None se ela passa."""
    if row.get("in_stock", "1").lower() in ("0", "false", "no"):
        return "sem estoque"
    if not _brl(row):
        return "moeda diferente de BRL"
    if parse_brl(row.get("search_price") or row.get("store_price")) is None:
        return "sem preço válido"
    title = row.get("product_name", "").strip()
    affiliate_url = row.get("aw_deep_link", "").strip()
    page_url = row.get("merchant_deep_link", "").strip() or affiliate_url
    if not title or not page_url:
        return "sem título ou link"
    if not matches_queries(title, queries):
        return "fora de SEARCH_QUERIES"
    return None


def _awin_product(
    source: str,
    row: dict[str, str],
    stats: dict[str, int] | None = None,
    queries: list[str] | None = None,
) -> Product | None:
    reason = _awin_rejection(row, queries or [])
    if reason is not None:
        _bump(stats, reason)
        return None
    price = parse_brl(row.get("search_price") or row.get("store_price"))
    title = row.get("product_name", "").strip()
    affiliate_url = row.get("aw_deep_link", "").strip() or None
    page_url = row.get("merchant_deep_link", "").strip() or affiliate_url or ""
    original = parse_brl(row.get("rrp_price"))
    if original is not None and original <= price:
        original = None
    external = row.get("aw_product_id") or row.get("merchant_product_id") or page_url
    return Product(
        source=source,
        external_id=external,
        title=title,
        url=page_url,
        price=price,
        original_price=original,
        image_url=row.get("aw_image_url") or row.get("merchant_image_url") or None,
        affiliate_url=affiliate_url,
        availability=Availability("available", "awin") if row.get("in_stock", "").lower() in ("1", "yes", "true") else None,
        category=_category(row.get("merchant_category") or row.get("category_name")),
        source_category_id=_category(row.get("category_id")),
    )


class AwinFeedCollector:
    """Feed de produtos oficial da Awin. O link de afiliado (aw_deep_link) já vem rastreado."""

    def __init__(
        self,
        source: str,
        feed_url: str,
        queries: list[str],
        *,
        refresh_minutes: int = 60,
        fetch: Callable[..., bytes] = fetch_bytes,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.source = source
        self.feed_url = feed_url
        self.queries = list(queries)
        self.refresh_seconds = refresh_minutes * 60
        self._fetch = fetch
        self._clock = clock
        self._cache: list[Product] | None = None
        self._cached_at = 0.0
        self.last_stats: dict[str, int] = {}
        self.drops: Counter = Counter()

    @bounded
    def collect(self) -> list[Product]:
        self.rejections = {}
        self.planner.metrics["feed"] += 1
        self.stale_seconds = 0
        now = self._clock()
        refreshed = False
        if self._cache is None or now - self._cached_at >= self.refresh_seconds:
            try:
                raw = _request(self, self.feed_url)
                rows = parse_feed(raw)
                if not rows:
                    raise InvalidContent("Feed sem linhas")
            except FETCH_ERRORS as exc:
                self.stale_seconds = max(1, int(now - self._cached_at))
                if self._cache is None:
                    raise CollectorError(f"feed da Awin falhou: {type(exc).__name__}") from None
                logger.warning("%s: feed falhou, usando cache anterior (%s)", self.source, type(exc).__name__)
                return self._as_fresh(self._cache, True, True)
            stats: dict[str, int] = {"lidas": len(rows)}
            drops: Counter = Counter()
            products = []
            ordered = self.planner.prioritize(rows, "aw_product_id", self.budget.policy.products, self.budget)
            for number, row in enumerate(ordered, 1):
                if self.budget.clock() >= self.budget.end:
                    raise CollectorError("Prazo do feed")
                with _normalize_item(self.source, number):
                    reason = _awin_rejection(row, self.queries)
                    if reason is not None:
                        if not reason.startswith("fora"):
                            _reject(self, row.get("aw_product_id") or row.get("merchant_product_id")
                                    or row.get("merchant_deep_link") or row.get("aw_deep_link"),
                                    unavailable=reason == "sem estoque")
                        drops[reason] += 1
                        _bump(stats, reason)
                        continue
                    product = _awin_product(self.source, row, None, self.queries)
                    if product:
                        if not self.budget.accept(product.external_id):
                            break
                        products.append(product)
                        _bump(stats, "aceitos")
            self.last_stats = stats
            self.drops = drops
            self._cache_partial = self.budget.truncated
            refreshed = True
            self._cache = products
            self._cached_at = now
            logger.info(
                "%s: %d linhas no feed, %d aceitas. Descartes: %s",
                self.source, len(rows), len(products), _format_drops(drops),
            )
        return self._as_fresh(self._cache, not refreshed)

    @staticmethod
    def _as_fresh(products: list[Product], cached=False, failed=False) -> list[Product]:
        # Cópia com o fetched_at ORIGINAL (hora da leitura do feed): dado em cache
        # não "rejuvenesce" a cada ciclo. Quem limita a idade é FEED_MAX_AGE_MINUTES.
        return [replace(p, cached=cached, refresh_failed=failed) for p in products]


# ---------------------------------------------------------------- Mercado Livre

class MercadoLivreCollector:
    source = "mercadolivre"
    search_url = "https://api.mercadolibre.com/sites/MLB/search"

    def __init__(
        self,
        queries: list[str],
        *,
        auth: Any = None,
        allow_refresh: bool = True,
        pause: float = 1.5,
        limit: int = 50,
        pagination: bool = False,
        fetch: Callable[..., Any] = fetch_json,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.queries = list(queries)
        self.auth = auth
        self.allow_refresh = allow_refresh
        self.pause = pause
        self.limit = limit
        self.pagination = pagination
        self._fetch = fetch
        self._sleep = sleep
        self.last_stats: dict[str, int] = {}

    def _get(self, url: str) -> Any:
        headers = self.auth.header() if self.auth is not None else None
        try:
            return _request(self, url, headers)
        except HttpError as exc:
            if exc.status in (401, 403) and not self.allow_refresh:
                logger.warning("Mercado Livre: acesso recusado no diagnóstico. Renovação OAuth desativada.")
            if exc.status == 401 and self.auth is not None and self.allow_refresh:
                self.auth.invalidate()  # token venceu: renova e tenta uma vez
                return _request(self, url, self.auth.header())
            raise

    @bounded
    def collect(self) -> list[Product]:
        # A busca MLB existente só confirma q, limit e condition.
        pages = range(1, self.budget.policy.pages + 1) if self.pagination else [1]
        return _pages(self, self.planner.queries(self.queries), pages, "results")

    def page(self, query, number):
        params = {"q": query, "limit": self.limit, "condition": "new"}
        if self.pagination:
            params["offset"] = (number - 1) * self.limit
        params = urllib.parse.urlencode(params)
        return self._get(f"{self.search_url}?{params}")

    def parse(self, item):
        product = _product_from_item(self.source, item, "id", "title", "permalink",
                                     "price", "original_price", "thumbnail")
        if product and item.get("condition") in ("new", "used", "refurbished"):
            product.identity["condition"] = item["condition"]
        if not product:
            _reject(self, item.get("id") or item.get("permalink"),
                    unavailable=item.get("available_quantity") == 0)
        return product


def _pages(collector, queries, pages, field):
    collector.rejections = {}
    collector.last_stats = {}
    collector.access_paused = False
    budget = collector.budget
    products = {}
    successes = 0
    seen = {}
    stopped = set()
    error = None
    for page in pages:
        for index, query in enumerate(queries):
            if query in stopped:
                continue
            if len(budget.keys) >= budget.policy.products or budget.requests >= budget.policy.requests:
                budget.truncated = True
                break
            try:
                collector.planner.metrics[query.strategy] += 1
                data = collector.page(query.term, page)
                rows = data.get(field) if isinstance(data, dict) else None
                if not isinstance(rows, list):
                    raise InvalidContent("Página inválida")
            except (*FETCH_ERRORS, MlAuthError) as exc:
                if isinstance(exc, MlAuthError) or (isinstance(exc, HttpError) and exc.status in (401, 403, 429)):
                    collector.access_paused = True
                if isinstance(exc, MlAuthError) and not successes:
                    raise CollectorError(str(exc)) from None
                error = str(exc.status) if isinstance(exc, HttpError) else type(exc).__name__
                collector.partial = True
                stopped.add(query)
                if isinstance(exc, (Exhausted, MlAuthError)) or (
                        isinstance(exc, HttpError) and exc.status in (401, 403, 429)):
                    break
                continue
            successes += 1
            if not rows:
                stopped.add(query)
                continue
            fingerprint = set()
            # Reserva parte dos produtos para as próximas consultas possíveis.
            remaining = budget.policy.products - len(budget.keys)
            slots = min(len(queries) - index, budget.policy.requests - budget.requests + 1)
            share = (remaining + slots - 1) // slots
            ceiling = len(budget.keys) + share
            ordered = collector.planner.prioritize(rows, "id", share, budget)
            for number, item in enumerate(ordered, 1):
                if len(budget.keys) >= ceiling and (not isinstance(item, dict)
                                                    or str(item.get("id")) not in budget.keys):
                    collector.partial = True
                    break
                if budget.clock() >= budget.end:
                    budget.truncated = True
                    break
                _bump(collector.last_stats, "resultados")
                with _normalize_item(collector.source, number):
                    product = collector.parse(item)
                    if product:
                        if not budget.accept(product.external_id):
                            break
                        fingerprint.add(product.external_id)
                        products[product.dedupe_key] = product
                    else:
                        _bump(collector.last_stats, "incompletos")
            if not fingerprint and not any(isinstance(row, dict) for row in rows):
                collector.partial = True
            signature = frozenset(fingerprint)
            previous = seen.setdefault(query, set())
            if not signature or signature in previous:
                stopped.add(query)
            previous.add(signature)
            if budget.truncated:
                break
        else:
            continue
        break
    if error and not successes:
        raise CollectorError(f"Falha na busca ({error})")
    collector.last_stats["aceitos"] = len(products)
    return list(products.values())


def parse_sold(value: Any) -> int | None:
    """Unidades vendidas. O Mercado Livre pode mandar faixas ('RANGO_26_50') em vez de número: nesses casos devolve None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _brl(*records):
    return all(str(record.get(key, "BRL")).strip().upper() == "BRL"
               for record in records for key in ("currency", "currency_id", "currency_code"))


def _category(value):
    return str(value).strip() or None if type(value) in (int, str) else None


def _product_from_item(source: str, item: dict[str, Any], id_key: str, title_key: str,
                       url_key: str, price_key: str, original_key: str, image_key: str) -> Product | None:
    if not _brl(item) or item.get("available_quantity") == 0:
        return None
    price = parse_brl(item.get(price_key))
    title = str(item.get(title_key) or "").strip()
    url = str(item.get(url_key) or "").strip()
    if price is None or not title or not url:
        return None
    return Product(
        source=source,
        external_id=str(item.get(id_key) or url),
        title=title,
        url=url,
        price=price,
        original_price=parse_brl(item.get(original_key)),
        image_url=item.get(image_key) or None,
        sold_count=parse_sold(item.get("sold_quantity")),
        availability=Availability("available", source) if type(item.get("available_quantity")) is int
        and item["available_quantity"] > 0 else None,
        category=_category(item.get("category_name") or item.get("category")),
        source_category_id=_category(item.get("category_id")),
    )


# ---------------------------------------------------------------- Shopee (feed de produto do painel de afiliados)

def _norm_key(name: str) -> str:
    return name.strip().lower().replace(" ", "_")


def _contains_word(text: str, word: str) -> bool:
    """Casa palavra inteira, inclusive no plural: 'capa' não casa com 'capacidade', 'capinha' casa com 'capinhas'."""
    pattern = r"(?<![a-z0-9])" + re.escape(normalize(word.strip())) + r"(?:e?s)?(?![a-z0-9])"
    return re.search(pattern, normalize(text)) is not None


def _shopee_rejection(
    row: dict[str, str],
    queries: list[str],
    min_rating: float,
    categories: list[str] | None = None,
    exclude: list[str] | None = None,
) -> str | None:
    """Motivo pelo qual a linha do feed da Shopee foi descartada, ou None se ela passa."""
    if parse_brl(row.get("price")) is None:
        return "sem preço"
    try:
        rating: float | None = float(row.get("item_rating") or "")
    except ValueError:
        rating = None
    if min_rating and rating is None:
        return "sem nota (SHOPEE_MIN_RATING exige nota)"
    if min_rating and rating < min_rating:
        return "nota abaixo de SHOPEE_MIN_RATING"
    title = row.get("title", "").strip()
    page = row.get("product_link", "").strip()
    if not title or not page.startswith("http"):
        return "sem título ou link"
    if not matches_queries(title, queries):
        return "fora de SEARCH_QUERIES"
    category = row.get("global_category1", "").strip()
    if categories and normalize(category) not in {normalize(c) for c in categories}:
        return "categoria fora de SHOPEE_CATEGORIES"
    if exclude and any(_contains_word(title, word) for word in exclude):
        return "palavra de SHOPEE_EXCLUDE"
    return None


def _shopee_product(
    row: dict[str, str],
    queries: list[str],
    min_rating: float,
    categories: list[str] | None = None,
    exclude: list[str] | None = None,
    stats: dict[str, int] | None = None,
) -> Product | None:
    if not _brl(row):
        return None
    reason = _shopee_rejection(row, queries, min_rating, categories, exclude)
    if reason is not None:
        _bump(stats, reason)
        if reason == "palavra de SHOPEE_EXCLUDE" and exclude:
            word = excluded_word(row.get("title", "").strip(), exclude)
            if word is not None:
                _bump(stats, f"excluido:{word}")
        return None
    price = parse_brl(row.get("price"))
    sale = parse_brl(row.get("sale_price"))
    if sale is not None and sale < price:
        current, original = sale, price
    else:
        current, original = price, None
    rating = float(row["item_rating"]) if (row.get("item_rating") or "").strip() else None
    title = row.get("title", "").strip()
    page = row.get("product_link", "").strip()
    affiliate = row.get("product_short_link", "").strip() or None
    category = row.get("global_category1", "").strip()
    item_id = row.get("itemid", "").strip()
    evidence = enrich(row)
    return Product(
        source="shopee",
        external_id=item_id or page,
        title=title,
        url=page,
        price=current,
        original_price=original,
        image_url=row.get("image_link", "").strip() or None,
        affiliate_url=affiliate,
        rating=rating,
        category=category or None,
        source_category_id=evidence["explicit"].get("category_id", {}).get("value"),
        enrichment=evidence,
    )


class _ShopeeFormat(InvalidContent):
    """Marcador interno do parser, sem dados da linha."""


def _shopee_failure(exc):
    # Somente categorias locais e código numérico atravessam a fronteira do coletor.
    if isinstance(exc, (HttpError, urllib.error.HTTPError)):
        status = exc.status
        if type(status) is int and 100 <= status <= 599:
            return CollectorError("HTTP Shopee", reason="http", status=status)
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, OSError):
        exc = exc.reason
    if isinstance(exc, _ShopeeFormat):
        return CollectorError("Formato Shopee", reason=exc.args[0])
    for error_type, reason in (
        (BlockedRedirect, "redirect"), (BlockedURL, "security"),
        (ContentTooLarge, "size"), (InvalidContent, "content"),
        (Exhausted, "budget"), (TimeoutError, "timeout"),
        (socket.gaierror, "dns"), (ssl.SSLError, "tls"),
        ((gzip.BadGzipFile, EOFError, zlib.error), "gzip"),
        ((OSError, http.client.HTTPException), "connection"),
        (UnicodeDecodeError, "encoding"), (csv.Error, "csv"),
    ):
        if isinstance(exc, error_type):
            return CollectorError("Falha no feed Shopee", reason=reason)
    return CollectorError("Falha no feed Shopee")


class ShopeeFeedCollector:
    """Lê o feed de produto da Shopee (CSV). Cada linha já traz o link de afiliado (product_short_link).
    O painel atualiza o feed uma vez por dia, então a leitura é espaçada."""

    source = "shopee"

    def __init__(
        self,
        feed_url: str,
        queries: list[str],
        *,
        min_rating: float = 0.0,
        refresh_minutes: int = 1440,
        categories: list[str] | None = None,
        exclude: list[str] | None = None,
        fetch: Callable[..., bytes] = fetch_bytes,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.routes = None
        self.feed_url = feed_url
        self.queries = list(queries)
        self.min_rating = min_rating
        self.categories = list(categories or [])
        self.exclude = list(exclude or [])
        self.refresh_seconds = refresh_minutes * 60
        self._fetch = fetch
        self._clock = clock
        self._cache: list[Product] | None = None
        self._cached_at = 0.0
        self.last_stats: dict[str, int] = {}
        self.drops: Counter = Counter()
        self.rows_read = 0

    def _read(self, raw: bytes, stats: dict[str, int]) -> list[Product]:
        content = feed_content(raw)
        self.digest = sha256(content).hexdigest()
        from heapq import nsmallest
        from product_quality import evaluate

        limit = self.routes.settings.shopee_scan_rows if self.routes else 50000
        drops = Counter()
        if self.routes:
            for funnel in self.routes.funnel.values():
                funnel.clear()

        def rows():
            with io.TextIOWrapper(io.BytesIO(content), encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream, strict=True)
                header = [_norm_key(k) for k in reader.fieldnames or []]
                if (not {"title", "price", "product_link"} <= set(header)
                        or len(header) != len(set(header)) or len(header) > 256):
                    raise _ShopeeFormat("header")
                for number, row in enumerate(reader, 1):
                    if number > limit:
                        raise CollectorError("Limite CSV", reason="scan_limit")
                    self.budget.check()
                    data = {_norm_key(k): v or "" for k, v in row.items() if k}
                    key = data.get("itemid", "").strip() or data.get("product_link", "").strip()
                    yield number, data, key

        # Última linha por anúncio, sem reter o CSV inteiro como objetos Python.
        last = {}
        self.rows_read = 0
        for number, _, key in rows():
            self.rows_read = number
            if key:
                last[sha256(key.encode()).digest()] = number
        if not self.rows_read:
            raise _ShopeeFormat("rows")
        stats["lidas"] = self.rows_read

        def candidates():
            for number, data, key in rows():
                if key and last[sha256(key.encode()).digest()] != number:
                    drops["duplicado anterior"] += 1
                    continue
                with _normalize_item(self.source, number):
                    reason = _shopee_rejection(data, [] if self.routes else self.queries, self.min_rating,
                                               None if self.routes else self.categories,
                                               None if self.routes else self.exclude)
                    if not _brl(data):
                        reason = "moeda diferente de BRL"
                    common = reason
                    if self.routes:
                        routes, reason = self.routes.classify(data, common, self.queries)
                    if reason is not None:
                        veto = common if self.routes else not reason.startswith(("fora", "categoria", "palavra"))
                        if key and veto:
                            if len(self.rejections) >= 10000 or len(key) > 8192:
                                raise CollectorError("Limite de vetos", reason="scan_limit")
                            self.rejections[key] = Product(self.source, key, "", "", 0)
                        drops[reason] += 1
                        _bump(stats, reason)
                        if reason == "palavra de SHOPEE_EXCLUDE" and self.exclude:
                            word = excluded_word(data.get("title", "").strip(), self.exclude)
                            if word:
                                _bump(stats, f"excluido:{word}")
                        continue
                    product = _shopee_product(data, [], self.min_rating)
                    if not product:
                        continue
                    rank = (number,)
                    if self.routes:
                        product.enrichment["routes"] = routes
                        quality = evaluate(product, self.routes.settings)
                        rank = (self.routes.shadow and routes == ["achadinhos"],
                                not product.is_valid() or bool(quality.conflicts),
                                -quality.score, -quality.relevance, product.dedupe_key)
                    _bump(stats, "candidatos")
                    yield rank, product

        capacity = max(0, self.budget.policy.products - len(self.budget.keys))
        selected = nsmallest(max(1, capacity), candidates(), key=lambda entry: entry[0])[:capacity]
        self.budget.check()
        products = [p for _, p in selected if self.budget.accept(p.external_id)]
        if products and self.routes:
            stamp = min(p.fetched_at for p in products)
            products = [replace(p, fetched_at=stamp) for p in products]
        stats["aceitos"] = len(products)
        stats["fora_do_corte"] = stats.get("candidatos", 0) - len(products)
        self.budget.truncated |= bool(stats["fora_do_corte"])
        self.drops = drops
        return products

    @bounded
    def collect(self) -> list[Product]:
        self.rejections = {}
        self.planner.metrics["feed"] += 1
        self.stale_seconds = 0
        now = self._clock()
        refreshed = False
        if self._cache is None or now - self._cached_at >= self.refresh_seconds:
            try:
                stats: dict[str, int] = {}
                products = self._read(_request(self, self.feed_url), stats)
            except FETCH_ERRORS as exc:
                self.stale_seconds = max(1, int(now - self._cached_at))
                if self._cache is None:
                    raise _shopee_failure(exc) from None
                logger.warning("Shopee: feed falhou, usando cache anterior (%s)", type(exc).__name__)
                return AwinFeedCollector._as_fresh(self._cache, True, True)
            self.last_stats = stats
            self._cache_partial = self.budget.truncated
            refreshed = True
            digest = getattr(self, "digest", None)
            if digest and digest == getattr(self, "_accepted_digest", None) and self._cache is not None:
                self._cached_at = now
                return AwinFeedCollector._as_fresh(self._cache, True)
            checkpoint = getattr(self, "checkpoint", None)
            if checkpoint is not None and digest and products:
                previous = checkpoint.get_kv("shopee:last_csv") or ""
                old, _, stamp = previous.partition("|")
                if old == digest:
                    products = [replace(p, fetched_at=datetime.fromisoformat(stamp)) for p in products]
                    refreshed = False
                else:
                    first = min(p.fetched_at for p in products)
                    checkpoint.set_kv("shopee:last_csv", digest + "|" + first.isoformat())
            self._accepted_digest = digest
            self._cache = products
            self._cached_at = now
            logger.info(
                "Shopee: %d linhas no feed, %d passaram nos filtros. Descartes: %s",
                self.rows_read, len(products), _format_drops(self.drops),
            )
        return AwinFeedCollector._as_fresh(self._cache, not refreshed)


# ---------------------------------------------------------------- KaBuM (API interna, NÃO oficial)

class KabumCollector:
    """API interna que o site da KaBuM usa. Não é oficial: desligada por padrão (KABUM_UNOFFICIAL_API).

    Use o feed da Awin (AWIN_FEED_KABUM) para o caminho oficial.
    """

    source = "kabum"
    base_url = "https://servicespub.prod.api.aws.grupokabum.com.br/catalog/v2/products-by-category"
    max_page = 20

    def __init__(
        self,
        categories: list[str] | None = None,
        *,
        pause: float = 2.0,
        fetch: Callable[..., Any] = fetch_json,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.categories = list(categories or [])
        self.pause = pause
        self._fetch = fetch
        self._sleep = sleep
        self._next_page = 1
        self.last_stats: dict[str, int] = {}

    @bounded
    def collect(self) -> list[Product]:
        start = self._next_page
        end = min(start + self.budget.policy.pages, self.max_page + 1)
        self._next_page = end if end <= self.max_page else 1
        return _pages(self, self.planner.queries(self.categories, popular=True), range(start, end), "data")

    def page(self, category, number):
        params = urllib.parse.urlencode(
            {"page_number": number, "page_size": 20, "sort": "most_searched", "is_prime": "false"}
        )
        return _request(self, f"{self.base_url}/{urllib.parse.quote(category)}?{params}")

    def parse(self, item):
        product = self._to_product(item)
        if not product:
            _reject(self, item.get("id"), unavailable=(item.get("attributes") or {}).get("available") is False)
        return product

    def _to_product(self, item: dict[str, Any]) -> Product | None:
        attrs = item.get("attributes") or {}
        if attrs.get("available") is False:
            return None
        offer = attrs.get("offer") or {}
        if not _brl(item, attrs, offer):
            return None
        final_price = parse_brl(
            offer.get("price_with_discount")
            or attrs.get("price_with_discount")
            or offer.get("price")
            or attrs.get("price")
        )
        slug = attrs.get("product_link")
        item_id = str(item.get("id") or "")
        url = (
            f"https://www.kabum.com.br/produto/{item_id}/{slug}"
            if slug and item_id
            else str(attrs.get("external_url") or "")
        )
        title = str(attrs.get("title") or "").strip()
        if final_price is None or not title or not url:
            return None
        stamps = attrs.get("stamps") or {}
        stamp_title = stamps.get("title") if isinstance(stamps, dict) else None
        return Product(
            source=self.source,
            external_id=item_id or url,
            title=title,
            url=url,
            price=final_price,
            original_price=parse_brl(attrs.get("price") or offer.get("price")),
            image_url=_photo_url(attrs),
            availability=Availability("available", "kabum") if attrs.get("available") is True else None,
            category=_category(attrs.get("category_name") or attrs.get("category")),
            source_category_id=_category(attrs.get("category_id")),
            note=f"Cupom: {stamp_title}" if stamp_title else None,
        )


# ---------------------------------------------------------------- JSON genérico

class GenericJsonCollector:
    """Endpoint JSON próprio. Filtra pelas buscas."""

    def __init__(
        self,
        source: str,
        api_url: str,
        queries: list[str],
        *,
        fetch: Callable[..., Any] = fetch_json,
    ) -> None:
        self.source = source
        self.api_url = api_url
        self.queries = list(queries)
        self._fetch = fetch
        self.last_stats: dict[str, int] = {}

    @bounded
    def collect(self) -> list[Product]:
        self.rejections = {}
        try:
            self.planner.metrics["keyword"] += 1
            data = _request(self, self.api_url)
        except FETCH_ERRORS as exc:
            raise CollectorError(f"endpoint falhou: {type(exc).__name__}") from None
        items = data if isinstance(data, list) else (data.get("results") or data.get("items") or [])
        products: list[Product] = []
        ordered = self.planner.prioritize(items, "id", self.budget.policy.products, self.budget)
        for number, item in enumerate(ordered, 1):
            if self.budget.clock() >= self.budget.end:
                self.partial = True
                break
            with _normalize_item(self.source, number):
                if not isinstance(item, dict):
                    continue
                product = _product_from_item(
                    self.source, item, "id", "title", "url", "price",
                    "original_price", "image_url",
                )
                if not product:
                    _reject(self, item.get("id") or item.get("url"), unavailable=item.get("available_quantity") == 0)
                if product and matches_queries(product.title, self.queries):
                    product.identity = attributes(item.get('identity'))
                    condition = item.get("condition")
                    if condition in ("new", "used", "refurbished"):
                        if product.identity.get("condition", condition) != condition:
                            product.commercial_error = True
                        product.identity["condition"] = condition
                    attach(product, item)
                    if getattr(self, "require_observation", False):
                        # V23 independent product APIs must expose a fresh observation.
                        from commercial import instant
                        try:
                            stamp = instant(item.get("observed_at"))
                            if (not product.availability or product.availability.confidence != "verified"
                                    or not product.availability.checked_at
                                    or instant(product.availability.checked_at) != stamp
                                    or product.identity.get("condition") != "new"
                                    or item.get("currency_id", item.get("currency")) != "BRL"):
                                raise ValueError("evidence")
                            product.fetched_at = stamp
                        except (ValueError, TypeError):
                            product.commercial_error = True
                    if not self.budget.accept(product.external_id):
                        break
                    products.append(product)
        self.last_stats = {"lidas": len(items), "aceitos": len(products)}
        return products
