"""Bot de promoções: coleta, filtra, gera link de afiliado e publica por canal."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import logging.handlers
import math
import os
import random
import signal
import sqlite3
import sys
import time
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import selection
import admission
import commercial_diversity
import find_collections
from finds import identify
from destinations import allowed_url
from affiliate import AffiliateLinkBuilder, Link

from collectors import (
    FETCH_ERRORS,
    AwinFeedCollector,
    GenericJsonCollector,
    KabumCollector,
    MercadoLivreCollector,
    excluded_word,
)
from availability import availability, expires_at, publishable
from collection_budget import Budget
from discovery import Planner, configured
from config import Settings, _restrict_permissions
from utils import oauth_tokens, redact
from fixtures import demo_products
from mercadolivre_auth import MercadoLivreAuth
from revalidation import review
from formatter import MessageTooLong, format_html, format_plain
from limits import limits
from models import Product
from monitor import label, observe
from notifiers import (
    BaileysWhatsAppChannel,
    BaileysWorker,
    Channel,
    SendResult,
    TelegramChannel,
    WhatsAppChannel,
)
from storage import SeenStore

logger = logging.getLogger("promos")


@dataclass
class CycleReport:
    destinations: dict = field(default_factory=dict)
    finds: dict = field(default_factory=dict)
    ranking: dict = field(default_factory=dict)
    diversity: Counter = field(default_factory=Counter)
    admission: Counter = field(default_factory=Counter)
    reviews: Counter = field(default_factory=Counter)
    processing_errors: int = 0
    selected: int = 0
    discarded: int = 0
    collected: int = 0
    candidates: int = 0
    effective_selected: int = 0
    send_attempts: int = 0
    simulated_attempts: int = 0
    confirmed_publications: int = 0
    posted: int = 0
    failed_sends: int = 0
    uncertain_sends: int = 0
    untracked_skipped: int = 0
    backlog: int = 0


class PrivateLog(logging.handlers.RotatingFileHandler):
    def _open(self):
        _restrict_permissions(Path(self.baseFilename), create=True)
        return super()._open()


class SafeFormatter(logging.Formatter):
    def __init__(self, secrets=()):
        super().__init__("%(asctime)s %(levelname)-7s %(message)s")
        self.secrets = secrets

    def format(self, record):
        return redact(super().format(record), self.secrets).replace("\r", " ").replace("\n", " ")


def setup_logging(level: str, log_file: str = "", *, secrets=()) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        for suffix in range(1, 6):
            previous = Path(f"{log_file}.{suffix}")
            if previous.exists():
                _restrict_permissions(previous)
        handlers.append(
            PrivateLog(log_file, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        )
    for handler in handlers:
        handler.setFormatter(SafeFormatter(secrets))
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=handlers,
        force=True,
    )


def build_collectors(settings: Settings, token_store=None, *, diagnostic: bool = False) -> list:
    auth = None
    provider = settings.v23_enabled and settings.v23_ml_verified_url
    if settings.ml_api_enabled and diagnostic and not provider:
        # Não disponibilizar ao coletor os meios para renovar um token, nem mesmo após 401.
        if settings.ml_access_token:
            auth = MercadoLivreAuth(access_token=settings.ml_access_token)
    elif settings.ml_api_enabled and not diagnostic and not provider and (settings.ml_client_id or settings.ml_access_token):
        auth = MercadoLivreAuth(
            client_id=settings.ml_client_id,
            client_secret=settings.ml_client_secret,
            refresh_token=settings.ml_refresh_token,
            access_token=settings.ml_access_token,
            store=token_store,
        )
    collectors: list = []
    if settings.ml_api_enabled and auth is not None:
        collectors.append(MercadoLivreCollector(settings.search_queries, auth=auth, pause=settings.ml_pause_seconds,
                                                allow_refresh=not diagnostic, pagination=settings.ml_pagination_enabled))
    for source, url in settings.awin_feeds.items():
        blocked_feeds = {"shopee", "mercadolivre"} | ({"kabum"} if settings.v23_enabled else set())
        if source.strip().casefold() in blocked_feeds:
            continue
        collectors.append(
            AwinFeedCollector(source, url, settings.search_queries, refresh_minutes=settings.awin_refresh_minutes)
        )
    if settings.kabum_unofficial and not settings.v23_enabled:
        collectors.append(KabumCollector(settings.kabum_categories, pause=settings.kabum_pause_seconds))
    for source, url in settings.generic_api_urls.items():
        if source.strip().casefold() in {"shopee", "mercadolivre"}:
            continue
        collectors.append(GenericJsonCollector(source, url, settings.search_queries))
    if settings.v23_enabled and settings.v23_shopee_verified_url:
        collectors.append(GenericJsonCollector("shopee", settings.v23_shopee_verified_url, settings.search_queries))
    if provider:
        from kw_ml_v231 import VerifiedCatalog
        collectors.append(VerifiedCatalog(settings.v23_ml_verified_url, settings.v23_ml_verified_token))
    groups, watches = configured(settings.category_queries, settings.watchlist)
    for collector in collectors:
        collector.policy = settings.collection
        if settings.v23_enabled and isinstance(collector, GenericJsonCollector) and collector.source in {"shopee", "amazon"}:
            collector.require_observation = True
        collector.planner = Planner(collector.source, groups, watches)
    return collectors


@dataclass
class PreviewChannel:
    """Saída exclusivamente local, sem cliente de rede, token ou sessão."""
    name: str
    kind: str
    secrets: tuple[str, ...] = ()

    def send(self, text: str, image_url: str | None = None) -> SendResult:
        print(f"[Prévia {self.kind}]\n{redact(text, self.secrets)}\n")
        return SendResult(True, dry_run=True)


def build_channels(settings: Settings, dry_run: bool) -> tuple[list[Channel], BaileysWorker | None]:
    if dry_run:
        secrets = tuple(settings.secrets())
        previews: list[Channel] = [PreviewChannel("telegram", "html", secrets)]
        if settings.whatsapp_configured:
            previews.extend(PreviewChannel(f"whatsapp:{target}", "plain", secrets) for target in settings.whatsapp_targets)
        return previews, None

    channels: list[Channel] = []
    if settings.telegram_configured:
        channels.append(
            TelegramChannel(settings.telegram_bot_token, settings.telegram_chat_id,
                            dry_run=dry_run, secrets=settings.secrets())
        )
    worker: BaileysWorker | None = None
    if settings.whatsapp_configured:
        if settings.whatsapp_mode == "baileys":
            worker = BaileysWorker(secrets=settings.secrets(), allowed_targets=settings.whatsapp_targets)
            for target in settings.whatsapp_targets:
                channels.append(
                    BaileysWhatsAppChannel(target, dry_run=dry_run, worker=worker, secrets=settings.secrets())
                )
        else:
            for target in settings.whatsapp_targets:
                channels.append(
                    WhatsAppChannel(settings.whatsapp_api_url, settings.whatsapp_api_key,
                                    settings.whatsapp_instance, target, dry_run=dry_run)
                )
    return channels, worker


ITEM_ERRORS = (ValueError, TypeError, LookupError, AttributeError, ArithmeticError, RuntimeError)


def valid_product(product: Product) -> bool:
    """Confere os dados externos antes de usá-los como chaves, preços ou payload."""
    if not isinstance(product, Product):
        return False
    try:
        fields = (product.source, product.external_id, product.title, product.url, product.image_url,
                  product.currency, product.note, product.affiliate_url, product.category, product.source_category_id, product.category_key, product.coupon,
                  product.coupon_note, product.price_context)
        for value in fields:
            if value is not None:
                if not isinstance(value, str):
                    return False
                value.encode("utf-8")
        if not isinstance(product.fetched_at, datetime) or not isinstance(product.retry_channels, tuple):
            return False
        if not all(isinstance(name, str) for name in product.retry_channels):
            return False
        for value in (product.price, product.original_price, product.rating):
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                return False
        sold = product.sold_count
        if sold is not None and (type(sold) is not int or sold < 0):
            return False
        return bool(product.source and product.is_valid() and product.fetched_at.utcoffset() is not None
                    and math.isfinite(product.discount_pct))
    except ITEM_ERRORS:
        return False


def _item_error(stage: str, product: Product, exc: Exception, destination: str = "") -> None:
    ref = hashlib.sha256(product.dedupe_key.encode()).hexdigest()[:12]
    logger.warning("Etapa=%s oferta=%s destino=%s erro=%s", stage, ref, destination, type(exc).__name__)


def collect_products(collectors: list, stats=None, *, failures=None) -> tuple[list[Product], list[str]]:
    products: list[Product] = []
    errors: list[str] = []
    budgets = {}
    for position, collector in enumerate(collectors):
        info = {"status": "failed", "count": 0}
        if stats is not None:
            stats[label(f"{position}:{collector.source}")] = info
        try:
            if "policy" in vars(collector):
                budget = budgets.setdefault(collector.source, Budget(collector.policy))
                start_count = budget.requests
                try:
                    got = collector.collect(budget=budget)
                finally:
                    info["requests"] = budget.requests - start_count
                    info["strategies"] = dict(collector.planner.metrics)
            else:
                got = collector.collect()
            if not isinstance(got, list):
                raise TypeError("lista de produtos esperada")
        except (*FETCH_ERRORS, *ITEM_ERRORS) as exc:
            reason = f"{collector.source}: {type(exc).__name__}"
            errors.append(reason)
            if failures is not None:
                failures.add(collector.source)
            logger.error("Falha na coleta %s", reason)
            continue
        if "planner" in vars(collector):
            info.update(collector.planner.summarize(filter(valid_product, got)))
        logger.info("%s: %d produtos", collector.source, len(got))
        stale = getattr(collector, "stale_seconds", 0)
        info.update(status="stale" if stale else "partial" if getattr(collector, "partial", False)
                    else "ok", count=len(got), stale_seconds=stale)
        if failures is not None and info["status"] != "ok":
            failures.add(collector.source)
        for index, item in enumerate(got, 1):
            if valid_product(item) or identifiable(item):
                products.append(item)
            else:
                logger.warning("Dados inválidos fonte=%s item=%d", collector.source, index)
        products.extend(vars(collector).get("rejections", {}).values())
    return products, errors


def discount_breakdown(products: list[Product], settings: Settings) -> Counter:
    """Quantas ofertas passam ou caem em cada filtro de desconto (para entender por que nada posta)."""
    counts: Counter = Counter()
    for product in products:
        if not valid_product(product):
            counts["inválida (título, link ou preço)"] += 1
        elif not product.has_discount:
            counts["sem preço original (sem desconto)"] += 1
        elif product.discount_pct < settings.min_discount_pct:
            counts[f"desconto abaixo de MIN_DISCOUNT_PCT ({settings.min_discount_pct:g}%)"] += 1
        elif product.discount_pct > settings.max_discount_pct:
            counts[f"desconto acima de MAX_DISCOUNT_PCT ({settings.max_discount_pct:g}%)"] += 1
        else:
            counts["ok"] += 1
    return counts


def identifiable(item):
    if not isinstance(item, Product):
        return False
    identity = item.external_id or item.url
    try:
        return all(isinstance(v, str) and v.strip() and v.encode("utf8")
                   for v in (item.source, identity))
    except UnicodeError:
        return False


def latest_observations(products, backlog, now=None) -> dict[str, Product]:
    best = {}
    for index, item in enumerate([*backlog, *products], 1):
        if not valid_product(item):
            logger.warning("Produto inválido na seleção item=%d", index)
            if not identifiable(item):
                continue
            if not isinstance(item.fetched_at, datetime) or item.fetched_at.utcoffset() is None:
                item = replace(item, price=0, fetched_at=now or datetime.now(timezone.utc))
        current = best.get(item.dedupe_key)
        if current is None or item.fetched_at > (current.recheck_after or current.fetched_at) or (
                not current.recheck_after and item.fetched_at == current.fetched_at):
            best[item.dedupe_key] = item
    return best


def pending_candidates(
    products: list[Product],
    backlog: list[Product],
    store,
    channel_names: list[str],
    settings: Settings,
    now: datetime,
) -> list[tuple[Product, list[str]]]:
    """Junta fila e produtos novos, remove duplicatas e devolve (produto, canais que ainda precisam)."""
    return _eligible(latest_observations(products, backlog, now), store, channel_names, settings, now)


def _filtered(best, settings, now, theme=None, matches=None, explore=False, rejected=None):
    for product in best.values():
        if not valid_product(product) or product.recheck_after:
            if rejected is not None:
                rejected[product.dedupe_key] = "produto, moeda ou link inválido"
            continue
        try:
            if not publishable(availability(product, settings, now), settings.availability_policy):
                if rejected is not None:
                    rejected[product.dedupe_key] = "disponibilidade ou validade"
                continue
            if product.discount_pct > settings.max_discount_pct:
                if rejected is not None:
                    rejected[product.dedupe_key] = "desconto acima do máximo"
                continue
            routes = product.enrichment.get("routes")
            can_find = routes is None or "achadinhos" in routes
            match = identify(product, theme, settings, now) if theme and can_find else None
            if match:
                matches[product.dedupe_key] = match
            elif not explore and product.discount_pct < settings.min_discount_pct:
                if rejected is not None:
                    rejected[product.dedupe_key] = "abaixo do mínimo e sem tema elegível"
                continue
            if settings.exclude_words and excluded_word(product.title, settings.exclude_words):
                if rejected is not None:
                    rejected[product.dedupe_key] = "termo excluído"
                continue
            if settings.min_sold or settings.require_sales_data:
                if product.sold_count is None and settings.require_sales_data:
                    if rejected is not None:
                        rejected[product.dedupe_key] = "vendas ausentes"
                    continue
                if product.sold_count is not None and product.sold_count < settings.min_sold:
                    if rejected is not None:
                        rejected[product.dedupe_key] = "vendas insuficientes"
                    continue
            score = product.score
            if not math.isfinite(score):
                raise ValueError("score")
            rank = (product.sold_count or 0, score) if settings.sort_by == "vendas" else (score,)
        except ITEM_ERRORS as exc:
            _item_error("ranking", product, exc)
            if rejected is not None:
                rejected[product.dedupe_key] = "pontuação inválida"
            continue
        yield rank, product


def _eligible(best, store, channel_names, settings, now, *, theme=None, finds=None, opportunities=None, rejected=None):
    candidates = []
    matches = {}
    filtered = _filtered(best, settings, now, theme, matches, opportunities is not None, rejected)
    for rank, product, needed, median in store.selection_batches(filtered, channel_names, settings, now):
        if finds is not None and product.dedupe_key in matches:
            finds.append((replace(product, price_context=None), needed, matches.pop(product.dedupe_key)))
        routes = product.enrichment.get("routes")
        if routes is not None and "promocoes" not in routes:
            continue
        ctx: str | None = None
        if settings.price_history_filter:
            if median is not None and median > 0:
                if product.price > median * (1 - settings.price_history_drop_pct / 100) + 1e-9:
                    if rejected is not None:
                        rejected[product.dedupe_key] = "preço acima do corte histórico"
                    continue
                drop_vs_median = (1 - product.price / median) * 100
                if round(drop_vs_median) >= 1:
                    ctx = f"{drop_vs_median:.0f}% abaixo da mediana de {settings.price_history_window_days} dias"
        if product.discount_pct < settings.min_discount_pct:
            if opportunities is not None:
                opportunities.append((replace(product, price_context=ctx), needed))
            if rejected is not None:
                rejected[product.dedupe_key] = "abaixo do desconto mínimo"
            continue
        candidates.append((rank, replace(product, price_context=ctx), needed))
    candidates.sort(key=lambda item: item[0], reverse=True)
    return [(product, needed) for _, product, needed in candidates]


def retry_delay(attempts: int, minimum: float) -> float:
    """Espera exponencial com jitter de 50 a 100% e piso definido pelo provedor."""
    ceiling = min(1800, 60 * 2 ** min(attempts - 1, 5))
    return max(minimum, random.uniform(ceiling / 2, ceiling))


def finish_attempt(store, job: int, result: SendResult, now: datetime, limit: int) -> None:
    if result.uncertain:
        store.finish(job, "UNKNOWN", now, message_id=result.message_id)
    elif result.ok:
        store.finish(job, "SENT", now, message_id=result.message_id)
    else:
        attempts, expiry = store.attempt_info(job)
        if result.permanent or attempts >= limit:
            store.finish(job, "FAILED", now)
            return
        delay = retry_delay(attempts, result.retry_after)
        if delay > (expiry - now).total_seconds():
            store.finish(job, "EXPIRED", now)
        else:
            store.finish(job, "RETRY", now, retry_at=now + timedelta(seconds=delay))


def run_cycle(
    settings: Settings,
    channels: list[Channel],
    builder: AffiliateLinkBuilder,
    store,
    products: list[Product],
    backlog: list[Product],
    *,
    now: datetime,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] | None = None,
    failed_sources=(),
    suspended_sources=(),
) -> tuple[CycleReport, list[Product]]:
    report = CycleReport(collected=len(products))
    by_name = {}
    for channel in channels:
        name = channel.name
        if isinstance(channel, TelegramChannel) and channel.chat_id:
            name += ":" + hashlib.sha256(channel.chat_id.encode()).hexdigest()
        by_name[name] = channel
        report.destinations[label(name)] = Counter()
    current_time = clock or (lambda: now)
    store.recover_queue(now, settings.delivery_max_attempts)
    saved = store.load_backlog()
    known = {item.dedupe_key for item in saved}
    saved.extend(item for item in backlog if valid_product(item) and item.dedupe_key not in known)
    if suspended_sources:
        # Preserva a fila histórica sem reservar entregas de rotas desativadas.
        saved = [p for p in saved if p.source not in suspended_sources]
        products = [p for p in products if p.source not in suspended_sources]
    latest = latest_observations(products, saved, now)
    previous = {p.dedupe_key: p for p in saved}
    fresh = {p.dedupe_key for p in products if valid_product(p) and not p.cached
             and latest.get(p.dedupe_key) is p} if failed_sources else set()
    held = []
    blocked = set()
    retired = set()
    for prior in saved:
        observation = latest[prior.dedupe_key]
        state = availability(observation, settings, now) if valid_product(observation) else None
        if observation.unavailable or state in ("removed", "unavailable"):
            retired.add(prior.dedupe_key)
        elif not publishable(state) or (
                settings.finds_mode == "active" and observation.cached and observation.refresh_failed):
            blocked.add(prior.dedupe_key)
            held.append(replace(prior, recheck_after=observation.fetched_at))
    rule = (find_collections.policy(settings.finds_collection)
            if settings.finds_mode != "disabled" else None)
    thematic = [] if rule else None
    extra = [] if settings.ranking_mode != 'legacy' else None
    candidates = _eligible(latest, store, list(by_name), settings, now,
                           theme=rule.theme if rule else None, finds=thematic, opportunities=extra)
    report.candidates = len(candidates)

    store.record_prices(p for p in products if valid_product(p) and not p.cached
                        and (not p.availability or publishable(availability(p, settings, now))))

    ready = []
    for product, needed in candidates:
        try:
            link: Link = builder.build(product)
            if not isinstance(link.tracked, bool) or not allowed_url(product.source, link.url, affiliate=link.tracked):
                raise ValueError("link")
        except ITEM_ERRORS as exc:
            report.processing_errors += 1
            _item_error("afiliado", product, exc)
            continue
        if settings.require_affiliate and not link.tracked:
            report.untracked_skipped += 1
            logger.warning("Sem link de afiliado para %s: oferta ignorada", product.source)
            continue
        ready.append((product, needed, link))

    projected = []
    if extra:
        for p, names in selection.historical_opportunities(store.conn, extra, settings, now):
            try:
                link = builder.build(p)
                failed = p.source in failed_sources and p.dedupe_key not in fresh
                if review(p, settings, link, now, failed=failed).allowed:
                    projected.append((p, names, link))
            except ITEM_ERRORS:
                continue
        if settings.ranking_mode == "intelligent":
            ready.extend(projected)
            candidates.extend((p, names) for p, names, _ in projected)
            report.candidates += len(projected)
            projected = []

    featured = []
    finds_only = set()
    promotions = ready
    if rule:
        try:
            failed = {p.dedupe_key for p, _, _ in thematic if p.source in failed_sources and p.dedupe_key not in fresh}
            collection, entries = find_collections.plan(
                store.conn, thematic, candidates, ready, builder, rule, settings, now, failed)
            report.finds = dict(collection.metrics, mode=settings.finds_mode)
            if settings.finds_mode == "shadow":
                report.finds["simulated_selected"] = len(collection.items)
            if settings.finds_mode == "active":
                featured = [entries[row.product.dedupe_key] for row in collection.items]
                keys = {p.dedupe_key for p, _, _ in featured}
                finds_only = keys.difference(p.dedupe_key for p, _, _ in ready)
                promotions = [entry for entry in ready if entry[0].dedupe_key not in keys]
                ready = featured + promotions
        except ITEM_ERRORS as exc:
            report.finds = dict(mode=settings.finds_mode, error=True)
            logger.warning("Achadinhos indisponíveis erro=%s", type(exc).__name__)

    if settings.admission_mode != "disabled":
        failures = {p.dedupe_key for p, _, _ in promotions
                    if p.source in failed_sources and p.dedupe_key not in fresh}
        promotions = admission.promotions(store.conn, promotions, settings, now, failures, report.admission)
        ready = featured + promotions
        logger.info("Admissão %s promoções=%s achadinhos=%s", settings.admission_mode,
                    dict(report.admission), report.finds.get("admission", {}))
    report.selected = len(ready)
    selected_keys = {item.dedupe_key for item, _, _ in ready}
    report.discarded = len(products) - len({p.dedupe_key for p in products
                                           if valid_product(p) and p.dedupe_key in selected_keys})
    refreshed = {p.dedupe_key for p in products if valid_product(p)
                 and p.dedupe_key in known and latest[p.dedupe_key] is p}
    store.stage(((p, names, expires_at(p, settings)) for p, names, _ in ready), now,
                superseded=(refreshed - selected_keys - blocked) | retired,
                held=held)
    remaining = settings.delivery_attempts_per_cycle
    last_attempt = store.destination_order()
    per_category: Counter = Counter()
    consumed = set()
    ordered = promotions
    if settings.ranking_mode != "legacy":
        failed_keys = {p.dedupe_key for p, _, _ in promotions if p.source in failed_sources and p.dedupe_key not in fresh}
        report.ranking.update(mode=settings.ranking_mode, filtered=len(latest) - len(ready))
        try:
            shadow_extra = [entry for entry in projected if entry[0].dedupe_key not in selected_keys]
            ordered = selection.ordered(store.conn, promotions, settings, now, report.ranking,
                                        consumed, failed_keys, shadow_extra)
        except ITEM_ERRORS as exc:
            logger.warning("Ranking indisponível erro=%s", type(exc).__name__)
            report.ranking["error"] = True
            if settings.ranking_mode == "intelligent":
                ordered = []
    if featured:
        ordered = find_collections.merge(store.conn, featured, ordered, promotions, collection, consumed, now)
    if settings.admission_mode == "active":
        themes = {p.dedupe_key: rule.theme.name for p, _, _ in featured}
        ordered = commercial_diversity.order(store.conn, ordered, consumed, now, themes, report.diversity)
    for product, needed, link in ordered:
        if not remaining or report.posted >= settings.max_posts_per_cycle:
            break
        category = (product.category_key if product.category_key != "other"
                    else (product.source, product.category or product.source_category_id))
        if per_category[category] >= settings.max_per_category_per_cycle:
            continue
        disclosure = settings.disclosure_text if link.tracked else ""

        any_ok = reserved = confirmed = False
        for name in sorted(needed, key=lambda key: last_attempt.get(key, "")):
            if not remaining:
                break
            channel = by_name.get(name)
            if channel is None:
                continue
            try:
                checked = current_time()
                failed = product.source in failed_sources and product.dedupe_key not in fresh
                prior = previous.get(product.dedupe_key)
                decision = review(product, settings, link, checked, previous=prior, failed=failed)
                report.reviews[decision.status] += 1
                if not decision.allowed:
                    continue
                formatter = format_html if channel.kind == "html" else format_plain
                display = (replace(product, original_price=None) if product.dedupe_key in finds_only
                           else product)
                text = formatter(display, link.url, disclosure, calculation=decision.cost)
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("mensagem")
                text.encode("utf-8")
            except ITEM_ERRORS as exc:
                report.processing_errors += 1
                report.destinations[label(name)]["format"] += 1
                store.format_failed(product, name, current_time(), isinstance(exc, MessageTooLong))
                _item_error("formatação", product, exc, hashlib.sha256(name.encode()).hexdigest()[:12])
                continue
            reserved_at = current_time()
            if reserved_at != checked:
                final = review(product, settings, link, reserved_at, previous=prior, failed=failed)
                if not final.allowed or final.cost != decision.cost:
                    report.reviews[decision.status] -= 1
                    report.reviews[final.status if not final.allowed else "inconclusive"] += 1
                    continue
            job = store.claim(product, name, reserved_at)
            if job is None:
                continue
            if not reserved:
                report.effective_selected += 1
                reserved = True
            remaining -= 1
            try:
                result: SendResult = channel.send(text, product.image_url)
                if (not isinstance(result, SendResult) or type(result.ok) is not bool
                        or type(result.retry_after) not in (int, float) or not math.isfinite(result.retry_after)
                        or result.retry_after < 0):
                    raise TypeError("resposta inválida")
            except (sqlite3.Error, MemoryError):
                raise
            except Exception as exc:
                logger.warning("Exceção no envio id=%d erro=%s", job, type(exc).__name__)
                # Após entrar no canal, não é seguro inferir que o provedor rejeitou.
                result = SendResult(False, "confirmação indisponível", uncertain=True)
            if result.dry_run:
                report.simulated_attempts += 1
            else:
                report.send_attempts += 1
                if result.ok and not result.uncertain and not confirmed:
                    report.confirmed_publications += 1
                    confirmed = True
            completed = current_time()
            if result.retry_after > 0:
                store.pause_destination(name, completed, result.retry_after)
            finish_attempt(store, job, result, completed, settings.delivery_max_attempts)
            status = "unknown" if result.uncertain else "sent" if result.ok else "failed"
            report.destinations[label(name)][status] += 1
            if result.uncertain or result.ok:
                consumed.add(product.dedupe_key)
            if result.uncertain:
                report.uncertain_sends += 1
                logger.warning("Entrega incerta id=%d. Verifique antes de reenviar.", job)
            elif result.ok:
                any_ok = True
            else:
                report.failed_sends += 1
                logger.error("Falha confirmada id=%d status=%s", job, result.status)
            sleep(settings.send_interval_seconds)
        if any_ok:
            report.posted += 1
            per_category[category] += 1
            logger.info("[ok] %s -%.0f%%", product.source, product.discount_pct)

    new_backlog = store.load_backlog()
    report.backlog = len(new_backlog)
    store.prune_price_history(now=now)
    logger.info(
        "Ciclo: %d coletados, %d candidatos, %d publicados, %d falhas de envio, "
        "%d incertos, %d sem afiliado, %d na fila",
        report.collected, report.candidates, report.posted, report.failed_sends,
        report.uncertain_sends, report.untracked_skipped, report.backlog,
    )
    return report, new_backlog


class InstanceLock:
    """Lock de arquivo não-bloqueante para impedir duas instâncias sobre o mesmo banco."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._fp = None

    def acquire(self) -> bool:
        if self.path.parent and str(self.path.parent) != ".":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        fp = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fp.close()
            return False
        self._fp = fp
        return True

    def release(self) -> None:
        if self._fp is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fp.close()
            self._fp = None


def format_collect_stats(collectors: list) -> list[str]:
    """Formata estatísticas de descarte e aceite preenchidas pelos coletores."""
    lines: list[str] = []
    for collector in collectors:
        stats = getattr(collector, "last_stats", None) or {}
        if not stats:
            continue
        base = [f"{k}={v}" for k, v in stats.items() if not k.startswith("excluido:")]
        excluded = sorted(
            ((k[len("excluido:"):], v) for k, v in stats.items() if k.startswith("excluido:")),
            key=lambda item: (-item[1], item[0]),
        )[:10]
        summary = ", ".join(base)
        if excluded:
            top = ", ".join(f"{word}({count})" for word, count in excluded)
            summary = f"{summary}; excluidos=[{top}]" if summary else f"excluidos=[{top}]"
        lines.append(f"  {collector.source}: {summary}")
    return lines


def _raise_interrupt(*_: object) -> None:
    raise KeyboardInterrupt


def _alert(channels: list[Channel], message: str) -> bool:
    for channel in channels:
        if isinstance(channel, TelegramChannel) and not channel.dry_run:
            return channel.send_alert(message).ok
    logger.error("ALERTA: %s", message)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bot de divulgação de promoções")
    parser.add_argument("--kw-plan", action="store_true", help="planejamento local supervisionado, sem envio")
    parser.add_argument("--demo", action="store_true", help="produtos de exemplo, sem rede e sem publicar")
    parser.add_argument("--once", action="store_true", help="executa um ciclo e encerra")
    parser.add_argument("--dry-run", action="store_true", help="mostra as mensagens sem enviar e sem gravar no banco")
    parser.add_argument("--collect-only", action="store_true", help="só coleta e lista os produtos")
    parser.add_argument("--limit", type=int, help="sobrescreve MAX_POSTS_PER_CYCLE")
    parser.add_argument("--verbose", action="store_true", help="log em DEBUG")
    parser.add_argument("--shopee-coverage", nargs="+", metavar="CSV", help="cobertura local de até oito feeds")
    local_options = ("mib", "expanded_mib", "rows", "seconds", "index_mib")
    for option in local_options:
        parser.add_argument("--coverage-" + option.replace("_", "-"), type=int,
                            help="limite exclusivo da cobertura local")
    parser.add_argument("--examples", type=int, help="amostras da cobertura local")
    args = parser.parse_args(argv)
    local = {key: vars(args).pop("coverage_" + key) for key in local_options}
    local = {key: value for key, value in local.items() if value is not None}
    if local and args.shopee_coverage is None:
        parser.error("Limites locais exigem --shopee-coverage")
    if args.shopee_coverage is not None:
        if any(v is not False and v is not None for k, v in vars(args).items()
               if k not in ("shopee_coverage", "examples")):
            parser.error("--shopee-coverage exige execução isolada")
        examples = 8 if args.examples is None else args.examples
        if len(args.shopee_coverage) > 8 or not 0 <= examples <= 40:
            parser.error("Máximo de 8 arquivos e de 40 exemplos")
        from shopee_coverage import run
        from coverage_stream import LocalLimits
        try:
            coverage_limits = LocalLimits(**local)
        except ValueError as exc:
            parser.error(str(exc))
        return run(args.shopee_coverage, examples, coverage_limits)
    if args.examples is not None:
        parser.error("--examples exige --shopee-coverage")

    if args.kw_plan:
        if any(v is not False and v is not None for k, v in vars(args).items() if k != "kw_plan"):
            parser.error("--kw-plan exige execução isolada")
        from kw_operator import run
        return run(Settings.from_env(read_only=True), InstanceLock)

    dry_run = args.dry_run or args.demo or args.collect_only
    if args.demo:
        settings = Settings(require_affiliate=False)
    elif dry_run:
        settings = Settings.from_env(read_only=True)
    else:
        settings = Settings.from_env()
    secrets = settings.secrets()
    if dry_run:
        settings = replace(settings, db_path=":memory:", log_file="", send_interval_seconds=0,
                           ml_client_id="", ml_client_secret="", ml_refresh_token="")
    if args.limit:
        settings.max_posts_per_cycle = max(args.limit, 1)
    setup_logging("DEBUG" if args.verbose else settings.log_level, settings.log_file, secrets=secrets)
    if dry_run and not args.demo:
        logger.warning("Diagnóstico com coleta externa. Mercado Livre sem renovação OAuth ou acesso ao banco. "
                       "A coleta autenticada pode ficar indisponível.")
    errors = settings.validate(dry_run=dry_run)
    if errors:
        for error in errors:
            logger.error("Configuração: %s", error)
        return 2
    if not args.demo:
        for note in settings.warnings(diagnostic=dry_run):
            logger.warning(note)

    lock: InstanceLock | None = None
    if not dry_run and settings.db_path != ":memory:":
        lock = InstanceLock(f"{settings.db_path}.lock")
        if not lock.acquire():
            logger.error("Outra instância já está em execução (lock em %s)", lock.path)
            return 1

    token_store: SeenStore | None = None
    store: SeenStore | None = None
    worker: BaileysWorker | None = None
    signal.signal(signal.SIGTERM, _raise_interrupt)
    token_context = oauth_tokens.set(())
    policy = limits.set(settings.downloads)
    collectors = []

    try:
        if (not dry_run and settings.ml_api_enabled and settings.ml_client_id
                and not (settings.v23_enabled and settings.v23_ml_verified_url)):
            token_store = SeenStore(settings.db_path)

        if args.collect_only:
            if args.demo:
                collectors, products, errors = [], demo_products(), []
            else:
                collectors = build_collectors(settings, diagnostic=True)
                products, errors = collect_products(collectors)
            for product in sorted(filter(valid_product, products), key=lambda p: p.discount_pct, reverse=True):
                tag = "afiliado" if product.affiliate_url else "sem afiliado"
                print(f"{product.discount_pct:5.1f}%  {product.price:>10.2f}  {product.source:<12} {tag:<12} {redact(product.title, secrets)[:60]}")
            print("\nMotivos de descarte na coleta:")
            for collector in collectors:
                drops = getattr(collector, "drops", None)
                if drops:
                    print(f"  {collector.source}: {', '.join(f'{r}: {n}' for r, n in drops.most_common())}")
            print("\nFiltro de desconto (sobre os produtos coletados):")
            for reason, count in discount_breakdown(products, settings).most_common():
                print(f"  {count:5d}  {reason}")
            print(f"\n{len(products)} produtos, {len(errors)} fontes com erro")
            shopee_failed = False
            if not args.demo:
                print("Total acima: coletores da fila comercial; a descoberta Shopee é separada.")
                if settings.v23_enabled and settings.v23_ml_verified_url:
                    print("Mercado Livre: catálogo autorizado configurado; conversão não é executada no diagnóstico.")
                elif not settings.ml_api_enabled:
                    print("Mercado Livre: ML_API_ENABLED desativado.")
                elif not settings.ml_access_token:
                    print("Mercado Livre: diagnóstico exige ML_ACCESS_TOKEN; não renova OAuth.")
                elif settings.v23_enabled:
                    print("Mercado Livre: resultados de busca são sinais; validação individual ocorre no ciclo V23.")
                from kw_shopee_probe import run as probe_shopee, show as show_shopee
                shopee_report = probe_shopee(settings)
                show_shopee(shopee_report)
                shopee_failed = shopee_report["state"] not in {"ok", "desativada"}
            stat_lines = format_collect_stats(collectors)
            if stat_lines:
                print("Resumo detalhado por fonte:")
                for line in stat_lines:
                    print(redact(line, secrets))
            return int(shopee_failed)

        builder = AffiliateLinkBuilder(settings.affiliate_templates, settings.amazon_tag,
                                       settings.ml_matt_tool, settings.ml_matt_word, strict_ml=True)
        channels, worker = build_channels(settings, dry_run)
        store = SeenStore(":memory:" if dry_run else settings.db_path)

        if args.demo:
            logger.info("=== MODO DEMO (nada é publicado) ===")
            run_cycle(settings, channels, builder, store, demo_products(), [], now=datetime.now(timezone.utc))
            return 0

        collectors = build_collectors(settings, token_store, diagnostic=dry_run)
        if settings.v23_enabled:
            from kw_ml_v231 import status as ml_status
            ml_flags = ml_status(settings)
            logger.info("ML V23.1: coleta_configurada=%s conversor_configurado=%s (acesso comercial não homologado)",
                        ml_flags["collection_configured"], ml_flags["converter_configured"])
        while True:
            try:
                started = time.monotonic()
                sources = {}
                failed_sources = set()
                products, _ = collect_products(collectors, sources, failures=failed_sources)
                v23_counts = {}
                if settings.v23_enabled:
                    from kw_v23 import Builder, ShopeeLinks, collect_signals, ml_item
                    from kw_ml_v231 import VerifiedCatalog, verify_search, merge_verified
                    provider = next((c for c in collectors if isinstance(c, VerifiedCatalog)), None)
                    ml_collector = next((c for c in collectors if isinstance(c, MercadoLivreCollector)), None)
                    ml_auth = ml_collector.auth if ml_collector else None
                    if ml_collector and getattr(ml_collector, "access_paused", False):
                        ml_auth = None
                        v23_counts["ml_access_paused"] = 1
                    lookup = ml_item
                    if provider:
                        ml_auth, lookup = provider, provider.lookup
                        v23_counts["ml_verified"] = sum(p.source == "mercadolivre" and valid_product(p) for p in products)
                        if "mercadolivre" in failed_sources:
                            ml_auth = None
                    else:
                        products, ml_counts = verify_search(products, settings, store, ml_auth)
                        v23_counts.update(ml_counts)
                        if ml_counts.get("ml_access_paused"):
                            ml_auth = None
                            failed_sources.add("mercadolivre")
                    extra, signal_counts = collect_signals(store, settings, ml_auth, catalog_products=products, lookup=lookup)
                    v23_counts = dict(Counter(v23_counts) + Counter(signal_counts))
                    if signal_counts.get("ml_access_paused"):
                        ml_auth = None
                        failed_sources.add("mercadolivre")
                    products.extend(extra)
                    products, merge_counts = merge_verified(products, settings, datetime.now(timezone.utc))
                    v23_counts = dict(Counter(v23_counts) + merge_counts)
                    logger.info("V23 sinais: %s", json.dumps(v23_counts, ensure_ascii=False))
                    shopee_links = (ShopeeLinks(settings.v23_shopee_app, settings.v23_shopee_secret)
                                    if settings.v23_shopee_verified_url else None)
                    builder = Builder(settings, store, diagnostic=dry_run, shopee=shopee_links,
                                      current_products=products, ml_auth=ml_auth, lookup=lookup)
                now = datetime.now(timezone.utc)
                if products:
                    logger.info("Descontos desta coleta: %s", dict(discount_breakdown(products, settings)))
                suspended = {"kabum"} if settings.v23_enabled else set()
                if not (settings.v23_enabled and settings.v23_shopee_verified_url):
                    suspended.add("shopee")
                if not any(c.source == "mercadolivre" for c in collectors):
                    suspended.add("mercadolivre")
                report, _ = run_cycle(settings, channels, builder, store, products, [], now=now,
                          clock=lambda: datetime.now(timezone.utc), failed_sources=failed_sources,
                          suspended_sources=suspended)
                if not dry_run:
                    if settings.v23_enabled:
                        from kw_v23 import snapshot
                        snapshot(store, settings, dict(Counter(v23_counts) + builder.counts), report, datetime.now(timezone.utc))
                    from kw_cycle import plan_cycle
                    planning = plan_cycle(store, products, settings, now, failed_sources=failed_sources)
                    if planning is not None:
                        logger.info("KW planejamento local: %s", planning)
                    metrics = observe(store, report, sources, datetime.now(timezone.utc), time.monotonic() - started,
                                      settings.alert_after_empty_cycles, lambda msg: _alert(channels, msg))
            except sqlite3.Error as exc:
                logger.critical("Persistência interrompida: %s", type(exc).__name__)
                raise
            if args.once:
                if not dry_run and (metrics["collection"] in ("failed", "partial")
                                    or metrics["publication"] in ("failed", "partial")
                                    or metrics["unknown"]):
                    return 1
                return 0
            logger.info("Aguardando %d min até o próximo ciclo", settings.poll_minutes)
            time.sleep(settings.poll_minutes * 60)
    except sqlite3.Error as exc:
        if not args.once:
            raise
        logger.critical("Erro SQLite: %s", type(exc).__name__)
        return 1
    except KeyboardInterrupt:
        logger.info("Encerrado.")
        return 130
    finally:
        oauth_tokens.reset(token_context)
        limits.reset(policy)
        with ExitStack() as cleanup:
            if lock is not None:
                cleanup.callback(lock.release)
            if worker is not None:
                cleanup.callback(worker.close)
            if token_store is not None:
                cleanup.callback(token_store.close)
            if store is not None:
                cleanup.callback(store.close)


if __name__ == "__main__":
    sys.exit(main())
