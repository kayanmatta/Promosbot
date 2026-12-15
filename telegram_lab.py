"""Prévia local do CSV Shopee. Não abre outros coletores ou canais."""
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
import re

import find_collections
import selection
from affiliate import AffiliateLinkBuilder, Link
from categories import LABELS
from collectors import ShopeeFeedCollector
from config import Settings
from formatter import format_html, MessageTooLong
from limits import limits
from models import Product
from priority import category
from revalidation import review
from storage import SeenStore
from utils import redact


@dataclass(frozen=True)
class Offer:
    product: Product
    link: Link
    text: str
    strategy: str


def now():
    return datetime.now(timezone.utc)


def destination(settings):
    return "telegram:" + sha256(settings.telegram_chat_id.encode()).hexdigest()


def collect(settings):
    source = ShopeeFeedCollector(
        settings.shopee_feed_url, settings.search_queries,
        min_rating=settings.shopee_min_rating, refresh_minutes=settings.shopee_refresh_minutes,
        categories=settings.shopee_categories, exclude=settings.shopee_exclude)
    source.policy = settings.collection
    products = source.collect()
    print(f"Shopee • {source.rows_read} linhas lidas, {len(products)} produtos coletados")
    print(f"Leitura local {now().isoformat(timespec='seconds')} • atualização na origem desconhecida")
    if source.partial:
        print("Leitura parcial pelos limites de coleta.")
    print("Categorias:", dict(Counter(p.category_key for p in products)))
    print("Descartes no CSV:", dict(source.drops))
    return products + list(source.rejections.values())


def prepare(core, store, products, settings, mode, categories):
    checked = now()
    latest = core.latest_observations(products, [], checked)
    selected = {k: p for k, p in latest.items() if p.source == "shopee"
                and (not categories or p.category_key in categories)}
    rule = find_collections.policy(settings.finds_collection) if mode != "promocoes" else None
    thematic = []
    extra = [] if settings.ranking_mode == "intelligent" else None
    candidates = core._eligible(selected, store, [destination(settings)], settings, checked,
                                theme=rule.theme if rule else None, finds=thematic, opportunities=extra)
    if extra:
        candidates.extend(selection.historical_opportunities(store.conn, extra, settings, checked))
    builder = AffiliateLinkBuilder(settings.affiliate_templates)
    ready = []
    for product, names in candidates:
        try:
            link = builder.build(product)
            if review(product, settings, link, checked).allowed:
                ready.append((product, names, link))
        except ValueError:
            continue

    featured = []
    consumed = set()
    if rule:
        collection, entries = find_collections.plan(
            store.conn, thematic, candidates, ready, builder, rule, settings, checked, set())
        featured = [entries[item.product.dedupe_key] for item in collection.items]
    keys = {p.dedupe_key for p, _, _ in featured}
    promotions = [] if mode == "achadinhos" else [
        entry for entry in ready if entry[0].dedupe_key not in keys]
    ordered = promotions
    if settings.ranking_mode != "legacy":
        ordered = selection.ordered(store.conn, promotions, settings, checked, {}, consumed, set())
    if featured:
        ordered = find_collections.merge(store.conn, featured, ordered, promotions, collection, consumed, checked)
    counts = Counter()
    offers = []
    for product, _, link in ordered:
        if counts[category(product)] >= settings.max_per_category_per_cycle:
            continue
        decision = review(product, settings, link, checked)
        if not decision.allowed:
            continue
        try:
            text = format_html(product, link.url, settings.disclosure_text if link.tracked else "",
                               calculation=decision.cost)
        except MessageTooLong:
            continue
        strategy = "achadinho" if product.dedupe_key in keys else "promoção"
        offers.append(Offer(product, link, text, strategy))
        consumed.add(product.dedupe_key)
        counts[category(product)] += 1
        if len(offers) >= min(10, settings.max_posts_per_cycle, settings.delivery_attempts_per_cycle):
            break
    print(f"Prévia • {len(offers)} selecionadas • ranking {settings.ranking_mode}")
    for i, offer in enumerate(offers, 1):
        safe = redact(offer.text, settings.secrets())
        status = "rastreável, comissão não comprovada" if offer.link.tracked else "sem rastreamento"
        print(f"\n{i}. {offer.strategy} • {status}")
        print("".join(c for c in safe if c.isprintable() or c == "\n"))
    if not offers:
        print("Sem ofertas elegíveis. Confira categoria, desconto, tema, histórico, disponibilidade e links.")
    return offers


def run(core, args):
    settings = Settings.from_env(read_only=True)
    if not settings.shopee_feed_url or not settings.telegram_configured:
        print("Configure SHOPEE_FEED_URL, TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID.")
        return 2
    if not re.fullmatch(r"[1-9][0-9]{0,18}", settings.telegram_chat_id):
        print("Use somente o identificador numérico positivo de uma conversa privada.")
        return 2
    categories = set(args.categories.split(",")) if args.categories else set()
    if categories - LABELS.keys() or args.limit is not None and not 1 <= args.limit <= 10:
        print("Limite de 1 a 10. Categorias:", ", ".join(LABELS))
        return 2
    settings = replace(settings, whatsapp_enabled=False, ml_client_id="", ml_client_secret="",
                       awin_feeds={}, generic_api_urls={}, log_file="",
                       affiliate_templates={k:v for k,v in settings.affiliate_templates.items() if k == "shopee"},
                       max_posts_per_cycle=min(10, args.limit or settings.max_posts_per_cycle))
    if settings.validate(dry_run=True):
        print("Configuração inválida. Confira os filtros, limites e regras comerciais.")
        return 2
    token = limits.set(settings.downloads)
    try:
        with SeenStore(":memory:") as store:
            prepare(core, store, collect(settings), settings, args.strategy or "promocoes", categories)
        return 0
    finally:
        limits.reset(token)
