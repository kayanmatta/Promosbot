"""Prévia local do CSV Shopee. Não abre outros coletores ou canais."""
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
import http.client
import json
from pathlib import Path
import re
import stat
import time
from urllib.parse import urlsplit

import find_collections
import selection
import admission
import commercial_diversity
from shopee_profile import preview_title
from shopee_discovery import Routes
import product_quality
from ranking import observation_kind
from affiliate import AffiliateLinkBuilder, Link
from categories import LABELS
from discount_quality import assess
from collectors import CollectorError, ShopeeFeedCollector
from outbound import BlockedURL, parse_url
from config import Settings
from availability import expires_at
from notifiers import TelegramChannel, SendResult, telegram_form
from formatter import TELEGRAM_CAPTION_MAX, MessageTooLong, format_html, telegram_size
from limits import limits
from models import Product
from priority import category
from revalidation import review
from storage import SeenStore
from utils import HttpError, open_url, redact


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


LAB = Path(__file__).resolve().parent / ".telegram-lab"


FEED_GUIDANCE = {
    "redirect": "Redirecionamento bloqueado. Confira o link HTTPS direto do feed no painel da Shopee.",
    "security": "Bloqueio de segurança. Verifique o destino público oficial e o DNS. Mantenha as proteções.",
    "size": "Tamanho excedido. Confira DOWNLOAD_FEED_BYTES e DOWNLOAD_EXPANDED_BYTES e o tamanho do CSV.",
    "content": "Feed vazio ou resposta incompleta. Confira a geração e a integridade do arquivo no painel.",
    "budget": "Orçamento de coleta esgotado. Confira os limites de requisições e tempo por fonte.",
    "timeout": "Tempo esgotado no download. Verifique a conexão e DOWNLOAD_TIMEOUT_SECONDS antes de repetir.",
    "scan_limit": "Limite de leitura ou de vetos atingido. Confira SHOPEE_SCAN_ROWS e divida o arquivo.",
    "csv_timeout": "Tempo esgotado ao processar o CSV. Confira o tamanho do feed e COLLECT_SECONDS.",
    "dns": "Falha de DNS. Confira o link oficial e a resolução de nomes da rede.",
    "tls": "Falha TLS. Confira o relógio do sistema e os certificados. Não desative a validação.",
    "connection": "Falha de conexão. Confira a rede e a disponibilidade da Shopee antes de repetir.",
    "gzip": "Arquivo compactado inválido ou truncado. Solicite um novo feed CSV ou gzip.",
    "encoding": "Formato inválido. Confira se o arquivo é CSV em UTF-8, simples ou gzip.",
    "header": "Cabeçalho inválido. Confira se o CSV usa vírgulas e contém title, price e product_link.",
    "rows": "CSV sem linhas de produtos. Confira a geração do catálogo no painel.",
    "csv": "Erro no processamento do CSV. Confira aspas, campos muito longos e integridade da exportação.",
}


def feed_diagnostic(error):
    # Nunca interpolar o texto da exceção, URLs, cabeçalhos ou dados do feed.
    status = error.status
    if error.reason == "http" and type(status) is int and 100 <= status <= 599:
        hints = {
            401: "autenticação exigida ou recusada. Confira a validade do link no painel de afiliados.",
            403: "acesso negado. Confirme as permissões do feed com a Shopee.",
            404: "endereço não encontrado. Copie novamente o link do feed de produtos.",
            410: "recurso removido. Verifique se o painel oferece um novo link.",
            408: "tempo esgotado no servidor. Tente novamente mais tarde.",
            429: "limite de requisições. Aguarde a janela indicada pelo provedor antes de repetir.",
        }
        fallback = ("indisponível no servidor. Tente novamente mais tarde." if status >= 500
                    else "requisição recusada. Confira o link e o acesso no painel.")
        return f"HTTP {status} • {hints.get(status, fallback)}"
    return FEED_GUIDANCE.get(error.reason, "Falha não classificada. Confira o feed e a configuração local.")


class LabFeed(ShopeeFeedCollector):
    def _read(self, raw, stats):
        self.raw_digest = sha256(raw).hexdigest()
        return super()._read(raw, stats)


def collect(settings, store, mode="promocoes"):
    if settings.shopee_sources.configured:
        from shopee_multi import MultiFeed
        source = MultiFeed(settings, mode)
        source.checkpoint = store
        try:
            products = source.collect()
            print("Catálogos Shopee", dict(source.last_stats), "campos divergentes", dict(source.fields))
            for name, info in source.cache.report.items():
                print(name, info["state"], info["rows"], "linhas")
            return [p for p in products if not p.refresh_failed]
        finally:
            source.close()
    source = LabFeed(
        settings.shopee_feed_url, settings.search_queries,
        min_rating=settings.shopee_min_rating, refresh_minutes=settings.shopee_refresh_minutes,
        categories=settings.shopee_categories, exclude=settings.shopee_exclude)
    source.policy = settings.collection
    source.routes = Routes(settings, mode)
    products = source.collect()
    print(f"Shopee • {source.rows_read} linhas lidas, {len(products)} produtos coletados")
    print("Orçamentos • linhas", settings.shopee_scan_rows, "• candidatos", settings.collection.products,
          "• fora do corte", source.last_stats.get("fora_do_corte", 0), "• lote", settings.max_posts_per_cycle)
    print(f"Leitura local {now().isoformat(timespec='seconds')} • atualização na origem desconhecida")
    if source.partial:
        print("Conjunto de candidatos limitado pelo orçamento de coleta.")
    for strategy, counters in source.routes.funnel.items():
        unique = sum(strategy in p.enrichment["routes"] for p in products)
        print(f"Funil CSV {strategy} • únicas {unique}", dict(counters))
    print("Categorias:", dict(Counter(p.category_key for p in products)))
    print("Descartes no CSV:", dict(source.drops))
    # Descartes exclusivos do CSV já foram contabilizados. Manter o veto
    # temporal quando o mesmo anúncio também apareceu em uma linha válida.
    keys = {p.dedupe_key for p in products}
    rows = products + [p for p in source.rejections.values() if p.dedupe_key in keys]
    # Um novo download do mesmo arquivo não é uma nova observação.
    stamp = store.get_kv("csv:" + source.digest)
    if not stamp and source.raw_digest != source.digest:
        # Compatibilidade com os hashes anteriores do gzip.
        stamp = store.get_kv("csv:" + source.raw_digest)
        if stamp and store.get_kv("latest_csv") == source.raw_digest:
            store.set_kv("csv:" + source.digest, stamp)
            store.set_kv("latest_csv", source.digest)
    if stamp:
        if store.get_kv("latest_csv") != source.digest:
            print("CSV anterior reapareceu após outra versão. Envio suspenso.")
            return []
        print("CSV repetido. Primeira leitura:", stamp)
        repeated = [replace(p, fetched_at=datetime.fromisoformat(stamp), cached=True) for p in rows]
        if repeated and now() > expires_at(repeated[0], settings):
            print("CSV desatualizado. Validade local esgotada.")
        return repeated
    print("CSV novo ou alterado localmente. Sem confirmação independente do preço.")
    first = min((p.fetched_at for p in rows), default=now()).isoformat()
    store.set_kv("csv:" + source.digest, first)
    store.set_kv("latest_csv", source.digest)
    return rows


def explain(store, offers, settings, checked, find_scores):
    batch = [(o.product, (), o.link) for o in offers]
    details = {}
    selection.evaluate(store.conn, batch, settings, checked, {}, details=details)
    for i, offer in enumerate(offers, 1):
        p = offer.product
        grade, confidence, history = details[p.dedupe_key]
        analysis = assess(p, history)
        score, trust = grade.total, confidence.total
        status = "link de afiliado reconhecido, comissão não comprovada" if offer.link.tracked else "sem rastreamento"
        print(f"\n{i}. {offer.strategy} • {p.category_key} • {status}")
        print(f"Score comercial {score:.1f}/100 • confiança heurística {trust:.1f}/100")
        quality = product_quality.evaluate(p, settings)
        print(f"Qualidade documental {quality.score:.1f} • cobertura {quality.coverage:.1f}% "
              f"• relevância {quality.relevance} • família {quality.context[-2]}")
        kind, codes = product_quality.identification(replace(p, title=redact(p.title, settings.secrets())))
        print(kind, *codes, "•", product_quality.reviews(p))
        print("Qualidade aparente", quality.apparent, "• qualidade física não verificada")
        print("Sinais do anúncio", quality.positive, "• ausentes", quality.unknown,
              "• negativos", quality.negative, "• conflitos", quality.conflicts)
        print("Observação", observation_kind(p, settings, checked), "• fontes históricas", history.sources,
              "• confirmação independente atual não verificada")
        print("Evidências", confidence.used, "• desconhecidas", confidence.unknown,
              "• negativas", confidence.negative, "• conflitos", confidence.contradictions)
        if not history.sufficient:
            print("Oportunidade sem histórico suficiente. Economia não comprovada.")
        if p.dedupe_key in find_scores:
            print(f"Score de achadinho {find_scores[p.dedupe_key]:.1f}/100")
        elif settings.ranking_mode != "intelligent":
            print(f"Score legado {p.score:.1f}")
        announced = f"{p.discount_pct:.1f}%" if p.has_discount else "não informado"
        print(f"Desconto anunciado {announced} • histórico local anterior em 30 dias: "
              f"{history.count} observações em {history.days} dias • {analysis.status}")
        if history.sufficient and analysis.historical_pct is not None:
            print(f"Mediana R$ {history.median:.2f} • desconto histórico {analysis.historical_pct:.1f}%")
        print("Imagem do feed sujeita a download" if image_for(p) else "Somente texto")
        safe = redact(offer.text, settings.secrets())
        print("".join(c for c in safe if c.isprintable() or c == "\n"))


def prepare(core, store, products, settings, mode, categories, *, compare=False):
    checked = now()
    latest = core.latest_observations(products, [], checked)
    name = destination(settings)
    store.recover_queue(checked, settings.delivery_max_attempts)
    if (store.get_kv("delivery_pause:" + name) or "") > checked.isoformat():
        print("Telegram em pausa por limite de envio. Nenhum envio será realizado.")
        return []
    blocked = {key for key, in store.conn.execute("""
        SELECT dedupe_key FROM delivery_queue WHERE channel=? AND
        (state='UNKNOWN' OR (state IN ('FAILED','EXPIRED') AND expires_at>=?)
        OR (state='RETRY' AND next_attempt>?))""", (name, checked.isoformat(), checked.isoformat()))}
    selected = {k: p for k, p in latest.items() if p.source == "shopee" and k not in blocked
                and (not categories or p.category_key in categories)}
    rejected = {k: "fila bloqueada ou entrega incerta" if k in blocked else "categoria não selecionada"
                for k in latest if k not in selected}
    rule = find_collections.policy(settings.finds_collection) if mode != "promocoes" else None
    thematic = []
    extra = [] if settings.ranking_mode == "intelligent" else None
    candidates = core._eligible(selected, store, [destination(settings)], settings, checked,
                                theme=rule.theme if rule else None, finds=thematic, opportunities=extra,
                                rejected=rejected)
    store.record_prices(p for p in latest.values() if p.source == "shopee" and core.valid_product(p)
                        and not p.cached and core.publishable(core.availability(p, settings, checked)))
    if extra:
        candidates.extend(selection.historical_opportunities(store.conn, extra, settings, checked))
    builder = AffiliateLinkBuilder(settings.affiliate_templates)
    ready = []
    for product, names in candidates:
        try:
            link = builder.build(product)
            decision = review(product, settings, link, checked)
            if decision.allowed:
                ready.append((product, names, link))
            else:
                rejected[product.dedupe_key] = ("sem rastreamento obrigatório" if not link.tracked
                                                and settings.require_affiliate else decision.reason)
        except ValueError:
            rejected[product.dedupe_key] = "link inválido"

    def choose(cfg):
        return select_batch(store, cfg, checked, mode, rule, thematic, candidates, ready,
                            builder, latest, rejected.copy())

    if not compare:
        return choose(settings)
    print("Seleção atual sem admissão")
    baseline = choose(replace(settings, admission_mode="disabled"))
    print("Seleção proposta com admissão")
    proposed = choose(replace(settings, admission_mode="active"))
    overlap = {o.product.dedupe_key for o in baseline} & {o.product.dedupe_key for o in proposed}
    print(f"Comparação • atual {len(baseline)} • proposta {len(proposed)} • comuns {len(overlap)}")
    return []


def select_batch(store, settings, checked, mode, rule, thematic, candidates, ready, builder, latest, rejected):
    examples = Counter()
    decisions = Counter()
    reasons = Counter()

    def observe(strategy, p, decision):
        decisions[strategy, decision.status] += 1
        if decision.status != "APPROVED":
            reasons.update((strategy, decision.status, reason) for reason in decision.reasons)
        if decision.status == "REVIEW" and examples[strategy] < 3:
            examples[strategy] += 1
            title = preview_title(redact(p.title, settings.secrets()), 64)
            kind, codes = product_quality.identification(replace(p, title=redact(p.title, settings.secrets())))
            print("REVIEW", strategy, title, "•", kind, *codes, "•", product_quality.reviews(p),
                  "• motivos", decision.reasons)

    find_scores = {}
    featured = []
    consumed = set()
    if rule:
        collection, entries = find_collections.plan(
            store.conn, thematic, candidates, ready, builder, rule, settings, checked, set(), observe=observe)
        featured = [entries[item.product.dedupe_key] for item in collection.items]
        find_scores = {item.product.dedupe_key: item.score.total for item in collection.items}
        if "admission" in collection.metrics:
            print("Admissão temática", dict(collection.metrics["admission"]))
        print("Avaliação temática:", dict(collection.metrics["rejected"]))
        promotion_keys = {p.dedupe_key for p, _, _ in ready} if mode != "achadinhos" else set()
        for product, _, _ in thematic:
            key = product.dedupe_key
            if key not in find_scores and key not in promotion_keys:
                entry = entries.get(key)
                if entry and settings.require_affiliate and not entry[2].tracked:
                    rejected[key] = "sem rastreamento obrigatório"
                else:
                    rejected[key] = "admissão, condições ou limite temático"
        if mode == "achadinhos":
            for product, _, _ in ready:
                rejected.setdefault(product.dedupe_key, "fora da coleção temática")
    keys = {p.dedupe_key for p, _, _ in featured}
    promotions = [] if mode == "achadinhos" else [
        entry for entry in ready if entry[0].dedupe_key not in keys]
    if settings.admission_mode != "disabled":
        metrics = Counter()
        promotions = admission.promotions(store.conn, promotions, settings, checked, set(), metrics, observe=observe)
        print("Admissão de promoções", dict(metrics))
        for strategy in ("promocoes", "achadinhos"):
            if mode in ("hibrido", strategy):
                print("Decisões", strategy, {s: decisions[strategy, s] for s in ("APPROVED", "REVIEW", "REJECTED")})
        print("Motivos por decisão", dict(reasons))
        retained = {p.dedupe_key for p, _, _ in promotions}
        for p, _, _ in ready:
            if mode != "achadinhos" and p.dedupe_key not in retained and p.dedupe_key not in keys:
                rejected[p.dedupe_key] = "fora da admissão"
    eligible = keys.union(p.dedupe_key for p, _, _ in promotions)
    excluded = Counter(rejected.get(k, "cooldown ou destino") for k in latest if k not in eligible)
    print(f"Produtos únicos {len(latest)} • elegíveis {len(eligible)} • rejeitados {sum(excluded.values())}")
    print("Motivos de rejeição:", dict(excluded))
    print(f"Links entre elegíveis • {sum(link.tracked for _, _, link in featured + promotions)} "
          f"com rastreamento reconhecido de {len(eligible)} • atribuição não verificada")
    ordered = promotions
    if settings.ranking_mode != "legacy":
        ordered = selection.ordered(store.conn, promotions, settings, checked, {}, consumed, set())
    if featured:
        ordered = find_collections.merge(store.conn, featured, ordered, promotions, collection, consumed, checked)
    metrics = Counter()
    before = []
    limit = min(10, settings.max_posts_per_cycle, settings.delivery_attempts_per_cycle)
    if settings.admission_mode == "active":
        def track(stream):
            counts = Counter()
            for entry in stream:
                cat = category(entry[0])
                if len(before) < limit and counts[cat] < settings.max_per_category_per_cycle:
                    before.append(entry[0])
                    counts[cat] += 1
                yield entry
        themes = {key: rule.theme.name for key in keys}
        ordered = commercial_diversity.order(store.conn, track(ordered), consumed, checked, themes, metrics)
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
            print("Mensagem acima do limite do Telegram.")
            continue
        strategy = "achadinho" if product.dedupe_key in keys else "promoção"
        offers.append(Offer(product, link, text, strategy))
        consumed.add(product.dedupe_key)
        counts[category(product)] += 1
        if len(offers) >= limit:
            break
    def coverage(products):
        return dict(total=len(products), fontes=dict(Counter(p.source for p in products)),
                    categorias=dict(Counter(p.category_key for p in products)),
                    familias=[p.commercial_family.family for p in products])

    if settings.admission_mode == "active":
        print("Antes da diversidade (projeção)", coverage(before))
        print("Depois da diversidade", coverage([o.product for o in offers]), dict(metrics))
    print(f"Prévia • {len(offers)} selecionadas • ranking {settings.ranking_mode} • "
          f"{len(eligible)-len(offers)} fora por limites, diversidade ou formatação")
    if offers:
        explain(store, offers, settings, checked, find_scores)
    else:
        print("Nenhuma oferta selecionada. Verifique os descartes acima.")
    return offers


CHAT_TYPES = {"private": "PRIVADO", "group": "GRUPO", "supergroup": "SUPERGRUPO", "channel": "CANAL"}


class TelegramSuspension(Exception):
    """Somente mensagens locais, sem dados de resposta do Telegram."""

    def __init__(self, method, reason, wait=0):
        super().__init__(f"{method} • {reason}")
        self.wait = wait


def api_failure(method, code, wait=0):
    hints = {
        400: "Confira o ID atual do chat e o acesso do bot.",
        401: "Confira a credencial do bot configurado.",
        403: "Acesso negado. Verifique se o bot participa do destino.",
        404: "Confira a configuração do bot e o acesso à API.",
        429: "Limite de requisições. Aguarde antes de repetir.",
    }
    if type(code) is not int or not 400 <= code <= 599:
        return TelegramSuspension(method, "Consulta recusada sem código válido.")
    hint = hints.get(code, "Verifique a disponibilidade da API e tente mais tarde.")
    return TelegramSuspension(method, f"código {code}. {hint}", wait)


def telegram_info(token, method, **fields):
    request = telegram_form(f"https://api.telegram.org/bot{token}/{method}", fields)
    try:
        raw = open_url(request, timeout=45, retries=1, retry_ambiguous=False)
    except HttpError as exc:
        raise api_failure(method, exc.status, exc.retry_after) from None
    except BlockedURL:
        raise TelegramSuspension(method, "Destino ou redirecionamento bloqueado por segurança.") from None
    except TimeoutError:
        raise TelegramSuspension(method, "Tempo esgotado ao consultar o Telegram.") from None
    except (OSError, http.client.HTTPException):
        raise TelegramSuspension(method, "Falha de conexão com o Telegram.") from None
    except ValueError:
        raise TelegramSuspension(method, "Resposta de transporte inválida ou acima do limite.") from None
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        raise TelegramSuspension(method, "Resposta JSON inválida.") from None
    if isinstance(payload, dict) and payload.get("ok") is False:
        params = payload.get("parameters")
        wait = params.get("retry_after") if isinstance(params, dict) else None
        raise api_failure(method, payload.get("error_code"), wait if type(wait) is int and wait > 0 else 0)
    if not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(payload.get("result"), dict):
        raise TelegramSuspension(method, "Resultado ausente ou inválido.")
    return payload["result"]


def require_right(data, field):
    method = "getChatMember" if field == "can_post_messages" else "getChat"
    value = data.get(field)
    if value is False:
        raise TelegramSuspension(method, f"{field} negado. Revise as permissões do bot.")
    if value is not True:
        raise TelegramSuspension(method, f"{field} ausente ou inválido. Permissão não comprovada.")


def verified_type(settings, offers):
    token = settings.telegram_bot_token
    target = settings.telegram_chat_id
    chat = telegram_info(token, "getChat", chat_id=target)
    kind = chat.get("type")
    if type(chat.get("id")) is not int or str(chat["id"]) != target:
        raise TelegramSuspension("getChat", "ID divergente ou inválido. Confira TELEGRAM_TEST_CHAT_ID.")
    if not isinstance(kind, str) or kind not in CHAT_TYPES:
        raise TelegramSuspension("getChat", "Tipo de conversa ausente ou não suportado.")
    if (kind == "private") != (chat["id"] > 0):
        raise TelegramSuspension("getChat", "Tipo incompatível com o sinal do ID.")
    if kind == "private":
        return kind
    if target != settings.telegram_test_chat_id:
        raise TelegramSuspension("getChat", "Destino coletivo exige TELEGRAM_TEST_CHAT_ID explícito.")
    bot = telegram_info(token, "getMe")
    if type(bot.get("id")) is not int or bot["id"] <= 0 or bot.get("is_bot") is not True:
        raise TelegramSuspension("getMe", "Identidade do bot não comprovada.")
    member = telegram_info(token, "getChatMember", chat_id=target, user_id=bot["id"])
    user = member.get("user")
    if (not isinstance(user, dict) or type(user.get("id")) is not int
            or user["id"] != bot["id"] or user.get("is_bot") is not True):
        raise TelegramSuspension("getChatMember", "Identidade do membro não confere com getMe.")
    status = member.get("status")
    if status not in ("administrator", "member"):
        reason = {"left": "Bot fora do destino.", "kicked": "Bot removido do destino.",
                  "restricted": "Bot restrito. Revise as permissões."}
        detail = reason.get(status) if isinstance(status, str) else None
        raise TelegramSuspension("getChatMember", detail or "Status ausente ou não autorizado.")
    if kind == "channel":
        if status != "administrator":
            raise TelegramSuspension("getChatMember", "Canal exige bot administrador.")
        # Para canais, can_post_messages rege tanto o texto quanto a foto.
        require_right(member, "can_post_messages")
        return kind
    if status == "administrator":
        return kind
    permissions = chat.get("permissions")
    if not isinstance(permissions, dict):
        raise TelegramSuspension("getChat", "Permissões padrão do grupo indisponíveis.")
    require_right(permissions, "can_send_messages")
    if any(image_for(o.product) and telegram_size(o.text) <= TELEGRAM_CAPTION_MAX for o in offers):
        require_right(permissions, "can_send_photos")
    return kind


def authorized(offers, settings, kind):
    label = CHAT_TYPES[kind]
    suffix = settings.telegram_chat_id[-3:]
    print(f"Telegram • {label} • destino ***{suffix}. Confira o ID completo antes de publicar.")
    if input(f"Digite {label} seguido de espaço e do ID completo: ") != label + " " + settings.telegram_chat_id:
        return False
    if any(not o.link.tracked for o in offers):
        if settings.require_affiliate or input("Para incluir links sem rastreamento, digite SEM COMISSAO: ") != "SEM COMISSAO":
            return False
    return input(f"Para enviar esta prévia, digite ENVIAR {len(offers)}: ") == f"ENVIAR {len(offers)}"


def image_for(product):
    if product.image_url and product.image_url.startswith("https://"):
        try:
            host = urlsplit(product.image_url).hostname or ""
        except ValueError:
            return None
        if any(host == d or host.endswith("." + d) for d in (
                "shopee.com.br", "shopee.com", "shopeemobile.com", "susercontent.com")):
            return product.image_url
    return None


def deliver(core, store, offers, settings):
    if not offers:
        return Counter()
    name = destination(settings)
    try:
        kind = verified_type(settings, offers)
    except TelegramSuspension as exc:
        if exc.wait > 0:
            store.pause_destination(name, now(), exc.wait)
        print("Envio suspenso •", exc)
        return Counter(suspensas=len(offers))
    if not authorized(offers, settings, kind):
        print("Nenhum envio autorizado.")
        return Counter()
    channel = TelegramChannel(settings.telegram_bot_token, settings.telegram_chat_id, secrets=settings.secrets())
    results = Counter()
    for i, offer in enumerate(offers):
        if i:
            time.sleep(settings.send_interval_seconds)
        p = offer.product
        stamp = now()
        if not review(p, settings, offer.link, stamp).allowed:
            print(f"Oferta {i+1} suspensa • revalidação local da oferta ou do link recusada.")
            results["suspensas"] += 1
            continue
        store.stage([(p, [name], expires_at(p, settings))], stamp)
        job = store.claim(p, name, now())
        if job is None:
            print(f"Oferta {i+1} suspensa • fila não liberou a reserva. Confira validade e pausa do destino.")
            results["suspensas"] += 1
            continue
        try:
            result = channel.send(offer.text, image_for(p))
            if not isinstance(result, SendResult) or result.dry_run or (result.ok and not result.message_id):
                result = SendResult(False, uncertain=True)
        except Exception:
            result = SendResult(False, uncertain=True)
        finished = now()
        core.finish_attempt(store, job, result, finished, settings.delivery_max_attempts)
        status = "incertas" if result.uncertain else "confirmadas" if result.ok else "falhas"
        results[status] += 1
        print(f"Oferta {i+1} • {status} • entrega local {job}")
        if result.retry_after > 0:
            store.pause_destination(name, finished, result.retry_after)
        if result.uncertain or result.retry_after or not result.ok:
            break
    return results


def lab_path(settings):
    database = LAB / "shopee.db"
    if LAB.is_symlink() or LAB.resolve() != LAB or Path(settings.db_path).resolve().parent == LAB:
        raise ValueError("Conflito de isolamento")
    LAB.mkdir(mode=0o700, exist_ok=True)
    for suffix in ("", "-wal", "-shm", "-journal", ".lock"):
        path = Path(str(database) + suffix)
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve() != path:
            raise ValueError("Arquivo inseguro")
    return database


def run(core, args):
    started = time.monotonic()
    try:
        settings = Settings.from_env(read_only=True)
    except (OSError, ValueError):
        print("Erro de configuração. Confira permissões, codificação UTF-8 e valores locais.")
        return 2
    if not settings.shopee_enabled:
        print("Configuração ausente. Defina SHOPEE_FEED_URL com o link do painel de afiliados.")
        return 2
    if not settings.shopee_sources.configured and not settings.shopee_feed_url.startswith("https://"):
        print("SHOPEE_FEED_URL inválida. Use o link HTTPS do feed de produtos da Shopee.")
        return 2
    try:
        if not settings.shopee_sources.configured:
            parse_url(settings.shopee_feed_url)
    except BlockedURL:
        print("SHOPEE_FEED_URL inválida ou bloqueada por segurança. "
              "Use o link HTTPS público sem credenciais embutidas.")
        return 2
    # Somente a cópia do laboratório usa o destino de teste. Nunca usar um grupo por fallback.
    target = settings.telegram_test_chat_id or settings.telegram_chat_id
    if not settings.telegram_bot_token or not target:
        print("Configuração incompleta. Confira TELEGRAM_BOT_TOKEN e TELEGRAM_TEST_CHAT_ID.")
        return 2
    if (not re.fullmatch(r"-?[1-9][0-9]{0,15}", target) or abs(int(target)) >= 2**52
            or (target.startswith("-") and not settings.telegram_test_chat_id)):
        print("Configure TELEGRAM_TEST_CHAT_ID com o ID numérico completo do destino autorizado.")
        return 2
    origin = "TELEGRAM_TEST_CHAT_ID" if settings.telegram_test_chat_id else "TELEGRAM_CHAT_ID (privado)"
    print("Destino do laboratório definido por", origin)
    settings = replace(settings, telegram_chat_id=target)
    categories = ({key.strip() for key in args.categories.split(",")}
                  if args.categories is not None else set())
    if categories - LABELS.keys() or args.limit is not None and not 1 <= args.limit <= 10:
        print("Limite de 1 a 10. Categorias:", ", ".join(LABELS))
        return 2
    settings = replace(settings, whatsapp_enabled=False, ml_client_id="", ml_client_secret="",
                       awin_feeds={}, generic_api_urls={}, log_file="",
                       affiliate_templates={k:v for k,v in settings.affiliate_templates.items() if k == "shopee"},
                       max_posts_per_cycle=min(10, args.limit or settings.max_posts_per_cycle))
    errors = settings.validate(dry_run=True)
    if errors:
        for error in errors:
            # Alguns validadores incluem o valor recebido depois do nome do campo.
            field = re.match(r"[A-Z][A-Z0-9_]+\b", error)
            if field:
                print("Configuração inválida. Confira", field.group())
            else:
                print("Configuração inválida. Confira os filtros de desconto e os limites locais.")
        return 2
    database = lab_path(settings)
    lock = core.InstanceLock(str(database) + ".lock")
    if not lock.acquire():
        print("Outro laboratório em execução.")
        return 1
    token = limits.set(settings.downloads)
    try:
        with SeenStore(str(database)) as store:
            try:
                products = collect(settings, store, args.strategy or "promocoes")
            except CollectorError as exc:
                print("Falha na coleta Shopee •", feed_diagnostic(exc))
                return 1
            preview = getattr(args, "admission_preview", False)
            offers = prepare(core, store, products, settings, args.strategy or "promocoes", categories,
                             compare=preview)
            if preview:
                print("Simulação encerrada sem contato com o Telegram.")
                return 0
            print(f"Processamento até a prévia: {time.monotonic()-started:.2f} s")
            results = deliver(core, store, offers, settings)
            print(f"Entregas confirmadas {results['confirmadas']} • falhas {results['falhas']} • "
                  f"incertas {results['incertas']} • suspensas {results['suspensas']} • "
                  f"sem tentativa {len(offers)-sum(results.values())}")
            print(f"Tempo total com confirmação: {time.monotonic()-started:.2f} s")
            return int(bool(results["falhas"] or results["incertas"] or results["suspensas"]))
    finally:
        limits.reset(token)
        lock.release()
