"""Bot de promoções: coleta, filtra, gera link de afiliado e publica por canal."""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import signal
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from affiliate import AffiliateLinkBuilder, Link
from collections import Counter

from collectors import (
    AwinFeedCollector,
    CollectorError,
    GenericJsonCollector,
    KabumCollector,
    MercadoLivreCollector,
    ShopeeFeedCollector,
)
from config import Settings
from fixtures import demo_products
from mercadolivre_auth import MercadoLivreAuth
from formatter import format_html, format_plain
from models import Product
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
    collected: int = 0
    candidates: int = 0
    posted: int = 0
    failed_sends: int = 0
    untracked_skipped: int = 0
    backlog: int = 0


def setup_logging(level: str, log_file: str = "") -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(
            logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        )
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=handlers,
        force=True,
    )


def build_collectors(settings: Settings, token_store=None) -> list:
    auth = None
    if settings.ml_client_id or settings.ml_access_token:
        auth = MercadoLivreAuth(
            client_id=settings.ml_client_id,
            client_secret=settings.ml_client_secret,
            refresh_token=settings.ml_refresh_token,
            access_token=settings.ml_access_token,
            store=token_store,
        )
    collectors: list = [
        MercadoLivreCollector(settings.search_queries, auth=auth, pause=settings.ml_pause_seconds)
    ]
    for source, url in settings.awin_feeds.items():
        collectors.append(
            AwinFeedCollector(source, url, settings.search_queries, refresh_minutes=settings.awin_refresh_minutes)
        )
    if settings.shopee_feed_url:
        collectors.append(
            ShopeeFeedCollector(
                settings.shopee_feed_url,
                settings.search_queries,
                min_rating=settings.shopee_min_rating,
                refresh_minutes=settings.shopee_refresh_minutes,
            )
        )
    if settings.kabum_unofficial:
        collectors.append(KabumCollector(settings.kabum_categories, pause=settings.kabum_pause_seconds))
    for source, url in settings.generic_api_urls.items():
        collectors.append(GenericJsonCollector(source, url, settings.search_queries))
    return collectors


def build_channels(settings: Settings, dry_run: bool) -> tuple[list[Channel], BaileysWorker | None]:
    channels: list[Channel] = []
    if settings.telegram_configured or dry_run:
        channels.append(
            TelegramChannel(settings.telegram_bot_token, settings.telegram_chat_id,
                            dry_run=dry_run, secrets=settings.secrets())
        )
    worker: BaileysWorker | None = None
    if settings.whatsapp_configured:
        if settings.whatsapp_mode == "baileys":
            if not dry_run:
                worker = BaileysWorker(secrets=settings.secrets())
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


def collect_products(collectors: list) -> tuple[list[Product], list[str]]:
    products: list[Product] = []
    errors: list[str] = []
    for collector in collectors:
        try:
            got = collector.collect()
        except CollectorError as exc:
            errors.append(f"{collector.source}: {exc}")
            logger.error("Coletor %s: %s", collector.source, exc)
            continue
        except Exception as exc:  # bug num coletor não derruba o ciclo
            errors.append(f"{collector.source}: erro inesperado: {exc}")
            logger.exception("Coletor %s falhou de forma inesperada", collector.source)
            continue
        logger.info("%s: %d produtos", collector.source, len(got))
        products.extend(got)
    return products, errors


def pending_candidates(
    products: list[Product],
    backlog: list[Product],
    store,
    channel_names: list[str],
    settings: Settings,
    now: datetime,
) -> list[tuple[Product, list[str]]]:
    """Junta fila e produtos novos, remove duplicatas e devolve (produto, canais que ainda precisam)."""
    max_age = timedelta(minutes=settings.backlog_max_age_minutes)
    best: dict[str, Product] = {}
    for product in [*backlog, *products]:
        if not product.is_valid():
            continue
        if not settings.min_discount_pct <= product.discount_pct <= settings.max_discount_pct:
            continue
        if now - product.fetched_at > max_age:
            continue
        current = best.get(product.dedupe_key)
        if current is None or (product.fetched_at, product.discount_pct) > (current.fetched_at, current.discount_pct):
            best[product.dedupe_key] = product

    candidates = []
    for product in best.values():
        needed = [
            name
            for name in channel_names
            if store.needs_delivery(product, name, now=now,
                                    cooldown_days=settings.repost_cooldown_days,
                                    drop_pct=settings.repost_price_drop_pct)
        ]
        if needed:
            candidates.append((product, needed))
    candidates.sort(key=lambda item: item[0].score, reverse=True)
    return candidates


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
) -> tuple[CycleReport, list[Product]]:
    report = CycleReport(collected=len(products))
    for product in products:
        if product.is_valid():
            store.record_price(product, now)

    by_name = {channel.name: channel for channel in channels}
    candidates = pending_candidates(products, backlog, store, list(by_name), settings, now)
    report.candidates = len(candidates)

    new_backlog: list[Product] = []
    per_category: Counter = Counter()
    for product, needed in candidates:
        if report.posted >= settings.max_posts_per_cycle:
            new_backlog.append(product)  # fica para o próximo ciclo
            continue
        category = product.category or product.source
        if per_category[category] >= settings.max_per_category_per_cycle:
            new_backlog.append(product)  # categoria já cheia neste ciclo: não deixa uma dominar
            continue
        link: Link = builder.build(product)
        if settings.require_affiliate and not link.tracked:
            report.untracked_skipped += 1
            logger.warning("Sem link de afiliado para %s: oferta ignorada", product.source)
            continue
        # O aviso de afiliado só entra quando o link é de fato rastreado.
        disclosure = settings.disclosure_text if link.tracked else ""

        any_ok = False
        for name in needed:
            channel = by_name.get(name)
            if channel is None:
                continue
            text = (
                format_html(product, link.url, disclosure)
                if channel.kind == "html"
                else format_plain(product, link.url, disclosure)
            )
            result: SendResult = channel.send(text, product.image_url)
            if result.ok:
                any_ok = True
                store.mark_sent(product, name, now)  # só este canal; os outros tentam de novo
            else:
                report.failed_sends += 1
                logger.error("Falha em %s para '%s': %s", name, product.title[:60], result.error)
            sleep(settings.send_interval_seconds)
        if any_ok:
            report.posted += 1
            per_category[category] += 1
            logger.info("[ok] %s -%.0f%% %s", product.source, product.discount_pct, product.title[:70])

    report.backlog = len(new_backlog)
    store.prune_price_history(now=now)
    logger.info(
        "Ciclo: %d coletados, %d candidatos, %d publicados, %d falhas de envio, %d sem afiliado, %d na fila",
        report.collected, report.candidates, report.posted, report.failed_sends,
        report.untracked_skipped, report.backlog,
    )
    return report, new_backlog


def _raise_interrupt(*_: object) -> None:
    raise KeyboardInterrupt


def _alert(channels: list[Channel], message: str) -> None:
    for channel in channels:
        if isinstance(channel, TelegramChannel) and not channel.dry_run:
            if channel.send_alert(message).ok:
                return
    logger.error("ALERTA: %s", message)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bot de divulgação de promoções")
    parser.add_argument("--demo", action="store_true", help="produtos de exemplo, sem rede e sem publicar")
    parser.add_argument("--once", action="store_true", help="executa um ciclo e encerra")
    parser.add_argument("--dry-run", action="store_true", help="mostra as mensagens sem enviar e sem gravar no banco")
    parser.add_argument("--collect-only", action="store_true", help="só coleta e lista os produtos")
    parser.add_argument("--limit", type=int, help="sobrescreve MAX_POSTS_PER_CYCLE")
    parser.add_argument("--verbose", action="store_true", help="log em DEBUG")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    if args.limit:
        settings.max_posts_per_cycle = max(args.limit, 1)
    setup_logging("DEBUG" if args.verbose else settings.log_level, settings.log_file)

    dry_run = args.dry_run or args.demo or args.collect_only  # listar não precisa de canal
    if args.demo:
        settings.require_affiliate = False
    errors = settings.validate(dry_run=dry_run)
    if errors:
        for error in errors:
            logger.error("Configuração: %s", error)
        return 2
    for note in settings.warnings():
        logger.warning(note)

    # O estado do token do ML vai sempre para o banco real: se o dry-run gastasse o refresh_token
    # sem salvar o novo, a próxima execução falharia.
    token_store = SeenStore(settings.db_path) if settings.ml_client_id and not args.demo else None

    if args.collect_only:
        products, errors = collect_products(build_collectors(settings, token_store))
        for product in sorted(products, key=lambda p: p.discount_pct, reverse=True):
            tag = "afiliado" if product.affiliate_url else "sem afiliado"
            print(f"{product.discount_pct:5.1f}%  {product.price:>10.2f}  {product.source:<12} {tag:<12} {product.title[:60]}")
        print(f"\n{len(products)} produtos, {len(errors)} fontes com erro")
        if token_store is not None:
            token_store.close()
        return 0

    builder = AffiliateLinkBuilder(settings.affiliate_templates, settings.amazon_tag,
                                   settings.ml_matt_tool, settings.ml_matt_word)
    channels, worker = build_channels(settings, dry_run)
    store = SeenStore(":memory:" if dry_run else settings.db_path)
    signal.signal(signal.SIGTERM, _raise_interrupt)

    try:
        if args.demo:
            logger.info("=== MODO DEMO (nada é publicado) ===")
            run_cycle(settings, channels, builder, store, demo_products(), [], now=datetime.now(timezone.utc))
            return 0

        collectors = build_collectors(settings, token_store)
        backlog: list[Product] = []
        empty_cycles = 0
        while True:
            try:
                now = datetime.now(timezone.utc)
                products, source_errors = collect_products(collectors)
                _, backlog = run_cycle(settings, channels, builder, store, products, backlog, now=now)
                empty_cycles = empty_cycles + 1 if not products else 0
                if empty_cycles == settings.alert_after_empty_cycles:
                    _alert(channels, f"⚠️ Nenhum produto coletado em {empty_cycles} ciclos. Erros: "
                                     + "; ".join(source_errors or ["sem erro registrado"]))
            except Exception:
                logger.exception("Erro inesperado no ciclo; tenta de novo no próximo intervalo")
            if args.once:
                return 0
            logger.info("Aguardando %d min até o próximo ciclo", settings.poll_minutes)
            time.sleep(settings.poll_minutes * 60)
    except KeyboardInterrupt:
        logger.info("Encerrado.")
        return 130
    finally:
        store.close()
        if token_store is not None:
            token_store.close()
        if worker is not None:
            worker.close()


if __name__ == "__main__":
    sys.exit(main())
