"""Coletores. Cada um devolve produtos ou lança CollectorError; o ciclo isola falhas por fonte."""
from __future__ import annotations

import csv
import gzip
import io
import logging
import time
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Callable

from mercadolivre_auth import MlAuthError
from models import Product
from utils import HttpError, fetch_bytes, fetch_json, normalize, parse_brl

logger = logging.getLogger(__name__)


class CollectorError(RuntimeError):
    pass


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


def parse_feed(raw: bytes) -> list[dict[str, str]]:
    """Lê feed da Awin em CSV ou XML, com ou sem gzip. Chaves sempre minúsculas."""
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    stripped = raw.lstrip()
    if stripped.startswith(b"<"):
        root = ET.fromstring(stripped)
        rows = []
        for element in root.iter():
            if _local(element.tag) in ("product", "item") and len(element):
                rows.append({_local(child.tag): (child.text or "").strip() for child in element})
        return rows
    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    return [
        {(key or "").strip().lower(): (value or "").strip() for key, value in row.items()}
        for row in reader
    ]


def _awin_product(source: str, row: dict[str, str]) -> Product | None:
    if row.get("in_stock", "1").lower() in ("0", "false", "no"):
        return None
    currency = row.get("currency", "BRL").upper() or "BRL"
    if currency != "BRL":
        return None
    price = parse_brl(row.get("search_price") or row.get("store_price"))
    title = row.get("product_name", "").strip()
    affiliate_url = row.get("aw_deep_link", "").strip() or None
    page_url = row.get("merchant_deep_link", "").strip() or affiliate_url or ""
    if price is None or not title or not page_url:
        return None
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

    def collect(self) -> list[Product]:
        now = self._clock()
        if self._cache is None or now - self._cached_at >= self.refresh_seconds:
            try:
                raw = self._fetch(self.feed_url)
                rows = parse_feed(raw)
            except Exception as exc:
                if self._cache is None:
                    raise CollectorError(f"feed da Awin falhou: {exc}") from exc
                logger.warning("%s: feed falhou, usando cache anterior (%s)", self.source, exc)
                return self._as_fresh(self._cache)
            products = []
            for row in rows:
                product = _awin_product(self.source, row)
                if product and matches_queries(product.title, self.queries):
                    products.append(product)
            self._cache = products
            self._cached_at = now
        return self._as_fresh(self._cache)

    @staticmethod
    def _as_fresh(products: list[Product]) -> list[Product]:
        stamp = datetime.now(timezone.utc)
        return [replace(p, fetched_at=stamp) for p in products]


# ---------------------------------------------------------------- Mercado Livre

class MercadoLivreCollector:
    source = "mercadolivre"
    search_url = "https://api.mercadolibre.com/sites/MLB/search"

    def __init__(
        self,
        queries: list[str],
        *,
        auth: Any = None,
        pause: float = 1.5,
        limit: int = 50,
        fetch: Callable[..., Any] = fetch_json,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.queries = list(queries)
        self.auth = auth
        self.pause = pause
        self.limit = limit
        self._fetch = fetch
        self._sleep = sleep

    def _get(self, url: str) -> Any:
        headers = self.auth.header() if self.auth is not None else None
        try:
            return self._fetch(url, headers)
        except HttpError as exc:
            if exc.status == 401 and self.auth is not None:
                self.auth.invalidate()  # token venceu: renova e tenta uma vez
                return self._fetch(url, self.auth.header())
            raise

    def collect(self) -> list[Product]:
        products: list[Product] = []
        failures: list[str] = []
        for index, query in enumerate(self.queries):
            if index:
                self._sleep(self.pause)
            params = urllib.parse.urlencode({"q": query, "limit": self.limit, "condition": "new"})
            try:
                data = self._get(f"{self.search_url}?{params}")
            except MlAuthError as exc:
                raise CollectorError(str(exc)) from exc
            except HttpError as exc:
                if exc.status in (401, 403):
                    raise CollectorError(
                        f"respondeu {exc.status}: a busca pública está bloqueada para este IP "
                        "ou exige token. Veja o README (seção Mercado Livre)."
                    ) from exc
                failures.append(f"'{query}': HTTP {exc.status}")
                continue
            except Exception as exc:
                failures.append(f"'{query}': {exc}")
                continue
            for item in data.get("results", []):
                product = _product_from_item(
                    self.source, item, "id", "title", "permalink", "price",
                    "original_price", "thumbnail",
                )
                if product:
                    products.append(product)
        if self.queries and len(failures) == len(self.queries):
            raise CollectorError("todas as buscas falharam: " + "; ".join(failures))
        for failure in failures:
            logger.warning("Mercado Livre: busca falhou %s", failure)
        return products


def _product_from_item(source: str, item: dict[str, Any], id_key: str, title_key: str,
                       url_key: str, price_key: str, original_key: str, image_key: str) -> Product | None:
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
    )


# ---------------------------------------------------------------- Shopee (feed de produto do painel de afiliados)

def _norm_key(name: str) -> str:
    return name.strip().lower().replace(" ", "_")


def _shopee_product(row: dict[str, str], queries: list[str], min_rating: float) -> Product | None:
    price = parse_brl(row.get("price"))
    if price is None:
        return None
    sale = parse_brl(row.get("sale_price"))
    if sale is not None and sale < price:
        current, original = sale, price
    else:
        current, original = price, None
    try:
        rating = float(row.get("item_rating") or "")
    except ValueError:
        rating = None
    if min_rating and (rating is None or rating < min_rating):
        return None
    title = row.get("title", "").strip()
    page = row.get("product_link", "").strip()
    affiliate = row.get("product_short_link", "").strip() or None
    if not title or not page.startswith("http") or not matches_queries(title, queries):
        return None
    item_id = row.get("itemid", "").strip()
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
        category=row.get("global_category1", "").strip() or None,
    )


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
        fetch: Callable[..., bytes] = fetch_bytes,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.feed_url = feed_url
        self.queries = list(queries)
        self.min_rating = min_rating
        self.refresh_seconds = refresh_minutes * 60
        self._fetch = fetch
        self._clock = clock
        self._cache: list[Product] | None = None
        self._cached_at = 0.0

    def _read(self, raw: bytes) -> list[Product]:
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        text = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        products = []
        for row in reader:
            normalized = {_norm_key(k): (v or "") for k, v in row.items() if k}
            product = _shopee_product(normalized, self.queries, self.min_rating)
            if product:
                products.append(product)
        return products

    def collect(self) -> list[Product]:
        now = self._clock()
        if self._cache is None or now - self._cached_at >= self.refresh_seconds:
            try:
                products = self._read(self._fetch(self.feed_url))
            except Exception as exc:
                if self._cache is None:
                    raise CollectorError(f"feed da Shopee falhou: {exc}") from exc
                logger.warning("Shopee: feed falhou, usando cache anterior (%s)", exc)
                return AwinFeedCollector._as_fresh(self._cache)
            self._cache = products
            self._cached_at = now
            logger.info("Shopee: feed lido, %d produtos passaram nos filtros", len(products))
        return AwinFeedCollector._as_fresh(self._cache)


# ---------------------------------------------------------------- KaBuM (API interna, NÃO oficial)

class KabumCollector:
    """API interna que o site da KaBuM usa. Não é oficial: desligada por padrão (KABUM_UNOFFICIAL_API).

    Use o feed da Awin (AWIN_FEED_KABUM) para o caminho oficial.
    """

    source = "kabum"
    base_url = "https://servicespub.prod.api.aws.grupokabum.com.br/catalog/v2/products-by-category"
    pages_per_cycle = 2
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

    def collect(self) -> list[Product]:
        products: list[Product] = []
        failures: list[str] = []
        pages = list(range(self._next_page, self._next_page + self.pages_per_cycle))
        self._next_page += self.pages_per_cycle
        if self._next_page > self.max_page:
            self._next_page = 1
        first = True
        for category in self.categories:
            for page in pages:
                if not first:
                    self._sleep(self.pause)
                first = False
                params = urllib.parse.urlencode(
                    {"page_number": page, "page_size": 20, "sort": "most_searched", "is_prime": "false"}
                )
                try:
                    data = self._fetch(f"{self.base_url}/{urllib.parse.quote(category)}?{params}")
                except Exception as exc:
                    failures.append(f"'{category}' p{page}: {exc}")
                    continue
                for item in data.get("data", []) if isinstance(data, dict) else []:
                    product = self._to_product(item)
                    if product:
                        products.append(product)
        if self.categories and len(failures) == len(self.categories) * len(pages):
            raise CollectorError("todas as categorias falharam: " + "; ".join(failures[:3]))
        for failure in failures:
            logger.warning("KaBuM: %s", failure)
        return products

    def _to_product(self, item: dict[str, Any]) -> Product | None:
        attrs = item.get("attributes") or {}
        if attrs.get("available") is False:
            return None
        offer = attrs.get("offer") or {}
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

    def collect(self) -> list[Product]:
        try:
            data = self._fetch(self.api_url)
        except Exception as exc:
            raise CollectorError(f"endpoint falhou: {exc}") from exc
        items = data if isinstance(data, list) else (data.get("results") or data.get("items") or [])
        products: list[Product] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            product = _product_from_item(
                self.source, item, "id", "title", "url", "price",
                "original_price", "image_url",
            )
            if product and matches_queries(product.title, self.queries):
                products.append(product)
        return products
