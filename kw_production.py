"""KW PROMOS: diagnóstico, coleta sem envio e operação do motor consolidado."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import sys
import time

import admission
from affiliate import Link
from config import Settings
from formatter import format_plain
from kw_ml_v231 import VerifiedCatalog, merge_verified, status as ml_status, verify_search
from kw_v23 import collect_signals, config_errors, gate, ml_item, source_ids
from kw_radar_intake import RadarIntake
from kw_ml_bridge import original_identity
from kw_pega import strip_tracking
from limits import limits
from main import InstanceLock, build_collectors, collect_products, setup_logging
from collectors import MercadoLivreCollector
from storage import SeenStore
from utils import redact

ML = "mercadolivre"
PREVIEW_KEY = "kw:production:preview"


def display_url(url, settings, *, hint=False):
    """Return a safe direct public URL, never third-party tracking or credentials."""
    try:
        clean = strip_tracking(url)
        p = urlsplit(clean)
        # Unresolved variant/seller parameters stay out of human-facing links.
        if p.query and not hint:
            return None
        clean = urlunsplit((p.scheme, p.netloc, p.path, "", ""))
        original_identity(clean)
        if any(secret and secret in clean for secret in settings.secrets()):
            return None
        return clean
    except (ValueError, TypeError):
        return None



def status(settings):
    flags = ml_status(settings)
    return {
        "version": "23.4",
        "mercado_livre": flags,
        "destinos": {"telegram": settings.telegram_configured,
                     "whatsapp": settings.whatsapp_configured},
        "banco_existente": Path(settings.db_path).is_file(),
        "erros_configuracao": settings.validate(dry_run=True),
        "publicacao": False,
        "acesso_comercial_confirmado": False,
    }


def collect_ml(store, settings, *, diagnostic, collectors_factory=build_collectors,
               discover=collect_signals):
    """Reuse the real V23 pipeline but never construct converters or channels."""
    collectors = [c for c in collectors_factory(settings, None if diagnostic else store,
                                                diagnostic=diagnostic) if c.source == ML]
    failures = set()
    products, errors = collect_products(collectors, failures=failures)
    counts = Counter()
    provider = next((c for c in collectors if isinstance(c, VerifiedCatalog)), None)
    ml_collector = next((c for c in collectors if isinstance(c, MercadoLivreCollector)), None)
    auth = ml_collector.auth if ml_collector else None
    lookup = ml_item
    if ML in failures or getattr(ml_collector, "access_paused", False):
        auth = None
        counts["ml_access_paused"] += 1
    if provider and ML not in failures:
        auth, lookup = provider, provider.lookup
    elif not provider:
        products, checks = verify_search(products, settings, store, auth)
        counts.update(checks)
        if checks.get("ml_access_paused"):
            auth = None
    extra, signals = discover(store, settings, auth, catalog_products=products, lookup=lookup)
    counts.update(signals)
    now = datetime.now(timezone.utc)
    products, merged = merge_verified(products + extra, settings, now)
    counts.update(merged)
    products = [p for p in products if p.source == ML]
    # A refused/limited commercial route cannot qualify offers during this round.
    blocked = bool(ML in failures or counts.get("ml_access_paused"))
    return products, counts, errors, now, blocked


def report_round(store, settings, *, diagnostic, collect=collect_ml, limit=20):
    products, counts, errors, now, blocked = collect(store, settings, diagnostic=diagnostic)
    # Only independent, current ML observations populate price history.
    # Diagnostic storage is in-memory, never the user's real database.
    if not blocked:
        store.record_prices(products)
    reasons = Counter()
    candidates = []
    for p in products:
        reason = "acesso_pausado" if blocked else gate(p, settings, now)
        if not reason and not settings.min_discount_pct <= p.discount_pct <= settings.max_discount_pct:
            reason = "desconto_fora_da_faixa"
        if reason:
            reasons[reason] += 1
        else:
            candidates.append(p)

    # Evaluate commercial readiness without assuming an affiliate link. This copy
    # of settings is used exclusively for local preview; never passed to main().
    preview_settings = replace(settings, require_affiliate=False)
    decisions = Counter()
    approved = admission.promotions(
        store.conn, [(p, [], Link(p.url, False)) for p in candidates],
        preview_settings, now, set(), decisions)
    eligible = {p.dedupe_key for p, _, _ in approved}
    sorted_products = sorted(candidates, key=lambda p: (p.dedupe_key in eligible, p.score), reverse=True)
    rows = []
    for p in sorted_products[:limit]:
        try:
            url = display_url(p.url, settings)
            if not url:
                reasons["url_previa_inconclusiva"] += 1
                continue
            # Redact source-controlled prose, then restore only the validated URL.
            marker = "KW-LINK-ORIGINAL"
            preview_text = redact(format_plain(p, marker), settings.secrets()).replace(marker, url)
            rows.append({"id": p.external_id, "titulo": redact(p.title, settings.secrets()),
                         "preco": p.price, "url_original": url,
                         "estado": "aguarda_link_oficial" if p.dedupe_key in eligible else "aguarda_curadoria",
                         "texto_previa": preview_text})
        except (ValueError, TypeError, ArithmeticError):
            reasons["formatacao"] += 1
    # Source URL hints are not promotions. Show no third-party price or text.
    hints = []
    if source_ids(settings):
        seen = set()
        cursor = ""
        for _ in range(10):
            page, cursor = RadarIntake(store, source_ids(settings)).page(after=cursor, limit=100)
            for row in page:
                if row["market"] != ML or row["received_url"] in seen:
                    continue
                try:
                    stamp = datetime.fromisoformat(row["observed_at"])
                    if not 0 <= (now - stamp).total_seconds() <= 1800:
                        continue
                except (ValueError, TypeError, KeyError):
                    continue
                seen.add(row["received_url"])
                url = display_url(row["received_url"], settings, hint=True)
                if len(hints) < limit and url:
                    hints.append({"url_original": url, "estado": "sinal_sem_preco_verificado"})
            if not cursor or len(hints) >= limit:
                break
    result = {"version":"23.3", "at":now.isoformat(), "publicacao":False,
            "historico_persistido":not diagnostic and not blocked,
            "coleta_configurada":ml_status(settings)["collection_configured"],
            "sinais_configurados":bool(source_ids(settings)), "acesso_pausado":blocked,
            "observacoes_verificadas":len(products), "sinais":dict(counts),
            "erros":errors, "descartes":dict(reasons), "curadoria":dict(decisions),
            "qualificados_sem_link":len(eligible), "previas":rows, "pistas":hints}
    if not diagnostic:
        # Bounded private snapshot for the existing authenticated panel.
        store.set_kv(PREVIEW_KEY, json.dumps(result, ensure_ascii=False))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="Verificação offline, sem segredos ou chamadas externas")
    for command in ("preview", "collect"):
        p = sub.add_parser(command, help="Descoberta ML sem conversor e sem publicar")
        p.add_argument("--limit", type=int, default=20)
        if command == "collect":
            p.add_argument("--watch", action="store_true", help="Repetir usando POLL_MINUTES")
    native = sub.add_parser("native", help="Piloto nativo do navegador (sem Pega e sem publicar)")
    native.add_argument("--authorized", action="store_true", help="Confirma autorização para automação pelo navegador")
    native_mode = native.add_mutually_exclusive_group()
    native_mode.add_argument("--login", action="store_true", help="Abre o perfil Edge para login manual")
    native_mode.add_argument("--convert-one", action="store_true", help="Testa uma geração no portal, sem publicar")
    native.add_argument("--limit", type=int, default=20)
    native.add_argument("--pages", type=int, default=3)
    start = sub.add_parser("start", help="Executar o motor normal com os destinos configurados")
    start.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env(read_only=True)
        if args.command == "native":
            from kw_ml_native import cli
            return cli(settings, args)
        if args.command == "status":
            print(json.dumps(status(settings), ensure_ascii=False, indent=2))
            return 0
        if not settings.v23_enabled:
            print("Configure KW_V23_ENABLED=true no .env para a operação consolidada.")
            return 2
        if args.command == "start":
            if settings.validate() or not ml_status(settings)["publication_configured"]:
                print("Bloqueio: configuração de publicação ML incompleta. Execute status.")
                return 2
            from main import main as engine
            # No implicit production execution; this subcommand is the explicit request.
            return engine(["--once"] if args.once else [])
        if not 1 <= args.limit <= 100:
            parser.error("--limit deve ficar entre 1 e 100")
        if config_errors(settings) or settings.collection.errors() or settings.downloads.errors():
            print("Configuração de coleta inválida. Execute status.")
            return 2
        if not (ml_status(settings)["collection_configured"] or source_ids(settings)):
            print("Nenhuma fonte ML ou de sinais configurada. Execute status.")
            return 2
        setup_logging(settings.log_level, "", secrets=settings.secrets())
        context = limits.set(settings.downloads)
        lock = None
        diagnostic = args.command == "preview"
        try:
            if not diagnostic:
                lock = InstanceLock(str(settings.db_path) + ".lock")
                if not lock.acquire():
                    print("Banco em uso. Pare o motor antes de iniciar coleta isolada.")
                    return 2
            with SeenStore(":memory:" if diagnostic else settings.db_path) as store:
                while True:
                    result = report_round(store, settings, diagnostic=diagnostic, limit=args.limit)
                    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
                    if diagnostic or not args.watch:
                        break
                    time.sleep(max(1, settings.poll_minutes)*60)
        finally:
            if lock:
                lock.release()
            limits.reset(context)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print("Operação interrompida: " + type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
