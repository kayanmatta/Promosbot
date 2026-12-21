"""Curadoria Global por anúncio. Não reserva entregas nem envia mensagens."""
import math
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

import admission
import demand
import identity
import matching
import product_quality
import ranking
import shopee_provenance
from affiliate import AffiliateLinkBuilder
from collectors import _shopee_product, excluded_word
from destinations import allowed_url
from discount_quality import assess
from price_analysis import summarize
from pricing import calculate
from revalidation import review
from tools.global_catalog import NAMES, OUT, PRIORITY, classify
from tools.global_offline import evidence
from tools.shopee_api_lab import identifier, number
from utils import normalize


OLD = re.compile(r"\b(?:(?:ps|play\s*station)\s*[-.]?\s*(?:[1-4](?:\s*(?:pro|slim|fat))?|one|vita|classic)|"
                 r"psp|psx|xbox\s*360|ddr[12])\b")
PART = re.compile(r"\b(?:mouse feet|feet para mouse|forma.*air\s*fryer|copo.*(?:reposicao|liquidificador)|"
                  r"fidget|almofadas? para|pecas? de reposicao|refil para|capa para)\b")
RISK = re.compile(r"\b(?:replica|primeira linha|falsificad[oa]|usad[oa]|recondicionad[oa]|seminov[oa])s?\b")
DEFAULT = ("prioritaria", "alta", "baixa", "otimo_preco")
# A simples menção a um aparelho compatível não identifica o produto principal.
MISMATCH = {
    1: r"protetor|palmilha|cadarco|limpador|sapat[eé]ira|lavar tenis",
    2: r"organizador|expositor|porta perfume|frasco|embalagem|reconstrutor|protetor termico|body splash",
    3: r"organizador|expositor|porta pinceis|necessaire|bolsa|espelho|maleta|esponj(?:a|inha)s?",
    4: r"cabo de aco|arame galvanizado",
    6: r"mouse|teclado|ferramentas|ssd|adaptador|carregador|suporte|mochila|para notebook|memoria ram",
    8: r"zigbee|controle remoto|casa inteligente",
    19: r"organizador|porta talheres|porta facas|afiador",
    20: r"cabo de carga|depilador|carregador para",
    24: r"smartwatch|relogio|pulseira|monitor de sono|monitor cardiaco|monitor de pressao",
    26: r"liquidificador|processador (?:de )?alimentos|gourmet|triturador|processador de cozinha",
    27: r"jogo|midia|para ps[1-5]|controle|gamepad|volante|joystick|cartucho|dock|carregador",
    30: r"mouse|teclado|suporte|para smartphone|cabo|carregador|fone",
    31: r"mouse|teclado|rato|para tablet|suporte|caneta|mesa digitalizadora",
}
MISMATCH[23] = MISMATCH[6]


def public_link(url, image=False):
    if not isinstance(url, str) or not allowed_url("media" if image else "shopee", url):
        return ""
    parts = urlsplit(url)
    host = parts.hostname
    if image:
        if not any(host.endswith("." + d) or host == d for d in (
                "susercontent.com", "shopee.com.br", "shopeemobile.com", "shopee.com")):
            return ""
    elif host not in {"shopee.com.br", "www.shopee.com.br"}:
        return ""
    return parts._replace(query="", fragment="").geturl()


def count(value):
    return int(value) if re.fullmatch(r"\d{1,15}", str(value)) else None


def policy(source, category, title):
    text = normalize(title)
    if source != "shopee":
        return "marketplace_sem_politica"
    if OLD.search(text) or re.search(r"\b(?:ps|play\s*station)\s*(?:i{1,3}|iv)\b", text):
        return "tecnologia_ultrapassada"
    if PART.search(text):
        return "acessorio_ou_classe_incorreta"
    if RISK.search(text):
        return "risco_condicao_autenticidade"
    if category in PRIORITY:
        mismatch = MISMATCH.get(NAMES.index(category))
        if mismatch and re.search(r"\b(?:" + mismatch + r")\b", text):
            return "categoria_incompativel"
    if category == NAMES[25] and re.search(r"\bddr3\b", text):
        return "geracao_memoria_legada"
    if category == NAMES[27] and re.search(r"\b(?:ps|play\s*station)\b", text) and not re.search(
            r"\b(?:ps|play\s*station)\s*-?\s*5\b", text):
        return "geracao_indefinida"
    if category == NAMES[27] and not re.search(
            r"\b(?:console|videogame|video game|ps5|playstation 5|nintendo switch|xbox series)\b", text[:32]):
        return "console_nao_identificado"
    if category == NAMES[2] and re.search(r"\b(?:inspirado|contratipo|decant|amostra)\b", text):
        return "perfume_nao_equivalente"
    if category in (NAMES[0], NAMES[16]) and re.search(r"\b(?:almofada|espuma|ponteira|estojo|protetor) para\b", text):
        return "acessorio_audio"
    if category in (NAMES[6], NAMES[23]) and re.search(r"\b(?:carcaca|bateria|fonte|suporte|tela) (?:de|para)\b", text):
        return "acessorio_notebook"
    if category == OUT:
        return "fora_global"
    return None


def api_row(item, names, *, registry=None, now=None):
    key = identifier(item.get("itemId"))
    shop = identifier(item.get("shopId"))
    price, maximum = (number(item.get(k)) for k in ("priceMin", "priceMax"))
    page = public_link(item.get("productLink"))
    if not (key and shop and price and maximum and 0 < price <= maximum and item.get("productName")
            and re.search(rf"/(?:product/{shop}/|[^/]+-i\.{shop}\.){key}/?$", urlsplit(page).path)):
        raise ValueError("anuncio_invalido")
    row = dict(itemid=key, _shop_id=shop, title=item["productName"], price=str(price), sale_price="",
               product_link=page, product_short_link=item.get("offerLink") or "",
               image_link=public_link(item.get("imageUrl"), True), shop_name=item.get("shopName") or "",
               item_rating=str(item.get("ratingStar") or ""), sold_count=str(item.get("sales", "")))
    for i, code in enumerate((item.get("productCatIds") or [])[:3], 1):
        if identifier(code):
            row["global_catid" + str(i)] = str(code)
            row["global_category" + str(i)] = names.get(str(code), "")
    if registry and now:
        return shopee_provenance.supplement(row, item, registry, now)
    return row


def merge(row, item, names):
    fresh = api_row(item, names)
    if row:
        if (row["itemid"] != fresh["itemid"] or normalize(row["title"].strip()) != normalize(fresh["title"].strip())
                or row.get("shop_name") and normalize(row["shop_name"].strip()) != normalize(fresh["shop_name"].strip())):
            raise ValueError("identidade_divergente")
        fresh = {**row, **{k: v for k, v in fresh.items() if v or k in (
            "price", "sale_price", "item_rating", "product_short_link", "image_link", "sold_count")}}
    return fresh


def history_for(observations, now, price):
    samples = []
    for stamp, value in sorted(observations.items()):
        if (now - timedelta(days=30)).isoformat() <= stamp < now.isoformat() and number(value) and number(value) > 0:
            samples.append(("shopee", stamp, number(value)))
    return summarize(samples, now, 30, 5, price, "BRL")


@dataclass(frozen=True)
class Variant:
    kind: str
    linked: bool
    reasons: tuple


OPTION_CONFLICTS = {"price_variant", "voltage", "capacity", "color", "size", "pack", "model",
                    "capacidade_indefinida"}
COLOR = r"(?:preto|branco|verde|azul|vermelho|rosa|cinza|bege|amarelo|roxo|marrom|black|white|pink|blue)"
SIZE = r"(?:tamanho\s*)?(?:pp|p|m|g|gg|xg|xgg|xs|s|l|xl|xxl|\d{2})"


def option_conflicts_with_title(title, option):
    for unit in ("gb|tb|mb", "v"):
        pattern = rf"\b(\d+)\s*({unit})\b"
        title_specs = set(re.findall(pattern, normalize(title)))
        option_specs = set(re.findall(pattern, normalize(option)))
        if title_specs and option_specs and not option_specs <= title_specs:
            return True
    return False


def variant(row, item, info, risks, conflicts, price, category):
    """Não deduz preço por opção a partir de extremos iguais."""
    reasons = set(risks) - {"preco_sem_opcao"}
    reasons.update(set(conflicts) & OPTION_CONFLICTS)
    options = [normalize(v.strip()) for v in (row.get("model_names") or "").split("|") if v]
    point = bool(item and identifier(item.get("itemId")) == row.get("itemid")
                 and number(item.get("priceMin")) == price == number(item.get("priceMax")))
    if item and not point:
        reasons.add("preco_por_variante")
    multi = len(options) > 1
    kind = "unica" if options else "nao_informada"
    if multi:
        if all(re.fullmatch(COLOR, v) for v in options):
            kind = "cor"
        elif category in (NAMES[1], NAMES[21]) and all(re.fullmatch(SIZE, v) for v in options):
            kind = "tamanho"
        elif any(re.search(r"\b(?:110|127|220|230|240)\s*v\b", v) for v in options):
            kind = "voltagem"
        elif any(re.search(r"\d+\s*(?:gb|tb|mb|ml|mah)\b", v) for v in options):
            kind = "capacidade"
        elif any(re.search(r"\b(?:cabo|capa|estojo|acessorio|carregador|kit)\b", v) for v in options):
            kind = "acessorio_ou_kit"
        else:
            kind = "configuracao_indefinida"
        reasons.add("preco_sem_opcao")
    elif options and re.search(r"\b(?:somente|apenas|so)\s+(?:o |a )?(?:cabo|capa|estojo|carregador|acessorio)\b", options[0]):
        kind = "acessorio_ou_kit"
        reasons.add("opcao_acessorio")
    elif re.search(r"\bbivolt\b", normalize(row["title"])) and not reasons:
        kind = "bivolt"
    elif "tensoes_multiplas" in reasons or "voltage" in reasons:
        kind = "voltagem"
    elif "capacidades_multiplas" in reasons or "capacity" in reasons:
        kind = "capacidade"
    if options and not multi and option_conflicts_with_title(row["title"], options[0]):
        reasons.add("opcao_divergente")
    basis = row.get("_price_basis") if row.get("_document") else None
    if basis in ("acessorio", "cupom", "pagamento"):
        reasons.add("preco_" + basis)
    if basis == "sem_variantes" and not options:
        kind = "sem_variantes"
    linked = point and (info["opcoes"] == 1 or kind == "sem_variantes") and not reasons
    if not linked:
        reasons.add("preco_nao_vinculado")
    return Variant(kind, linked, tuple(sorted(reasons)))


def weak_identity(title, category, attrs, quality):
    text = normalize(title)
    if not (category in (NAMES[0], NAMES[16], NAMES[29]) or
            re.search(r"\b(?:fone|earbuds?|headphones?|smartwatch)\b", text)):
        return False
    explicit = attrs.get("brand") and (attrs.get("model") or attrs.get("mpn"))
    if explicit and not quality.conflicts:
        return False
    generic = re.search(r"\b(?:xt[\s-]*11|y[\s-]*39|5s\s*pro|s20\s*pro\s*max)\b", text)
    return bool(generic or not quality.dimensions["specifications"])


def evaluate(row, cfg, now, observations, item=None, *, registry=None):
    """Vínculo comercial documentado não comprova autenticidade física."""
    if "_document" in row or "_price_basis" in row:
        verified = api_row(item, {}, registry=registry, now=now) if item else {}
        if not verified.get("_document") or any(
                row.get(field) != verified.get(field) for field in (
                    "itemid", "_shop_id", "title", "shop_name", "condition", "model_names",
                    "model_ids", "_document", "_price_basis")):
            raise ValueError("documento_incompativel")
    p = _shopee_product(row, [], 0)
    if not p or not p.is_valid() or not math.isfinite(p.price):
        raise ValueError("integridade")
    p.fetched_at = now
    p.seller = row.get("shop_name") or None
    signals = demand.Demand(product_sales=demand.counter(item.get("sales") if item else None),
                            rating=p.rating, review_count=demand.counter(ranking.rating_volume(p)))
    sales = signals.product_sales
    p.sold_count = sales.exact
    profile = identity.normalized(p)
    level = matching.evidence(profile)[1]
    category, role = classify(row, p.commercial_family.role)
    info, risks = evidence(row)
    if row.get("condition", "").strip().casefold() in ("refurbished", "recondicionado", "recondicionada"):
        info["condicao"] = "recondicionado"
    stock = "unknown"
    option = variant(row, item, info, risks, p.enrichment.get("ambiguous", ()), p.price, category)
    history = history_for(observations if option.linked else {}, now, p.price)
    cost = calculate(p, now)
    popularity = demand.popularity(p.source, sales)
    score = ranking.score(p, history, cost, stock, cfg, now, popularity=popularity, local_file=not item)
    trust = ranking.confidence(p, history, cost, stock, level, cfg, now, local_file=not item)
    deal = admission.decide(p, score, trust, history, cfg)
    q = deal.quality
    sale = assess(p, history)
    veto = [k for k in deal.reasons if k not in OPTION_CONFLICTS] if deal.status == "REJECTED" else []
    rule = policy(p.source, category, p.title)
    if rule:
        veto.append(rule)
    if excluded_word(p.title, cfg.shopee_exclude + cfg.exclude_words):
        veto.append("exclusao_global")
    if info["condicao"] in ("usado", "recondicionado", "possivel_usado", "conflito"):
        veto.append("condicao_incompativel")
    if p.rating is not None and p.rating < cfg.shopee_min_rating:
        veto.append("nota_abaixo_piso")
    if role == "part":
        veto.append("reposicao")
    if item:
        start, end = (count(item.get(k)) for k in ("periodStartTime", "periodEndTime"))
        if start and start > now.timestamp() or end and end < now.timestamp():
            veto.append("fora_periodo")
        if not start or not end:
            risks.append("periodo_desconhecido")
    if not public_link(p.url):
        veto.append("destino_invalido")
    if p.discount_pct > cfg.max_discount_pct:
        veto.append("desconto_acima_maximo")
    link = AffiliateLinkBuilder().build(p)
    checked = review(p, cfg, link, now)
    reasons = list(deal.reasons) if deal.status == "REVIEW" else []
    reasons.extend(option.reasons)
    if not info["opcoes"] and option.kind != "sem_variantes":
        reasons.append("opcao_nao_documentada")
    if deal.status == "REJECTED":
        reasons.extend(k for k in deal.reasons if k in OPTION_CONFLICTS)
    if "periodo_desconhecido" in risks:
        reasons.append("periodo_desconhecido")
    if not item:
        reasons.append("sem_revalidacao_api")
    if info["condicao"] != "novo_declarado":
        reasons.append("condicao_incerta")
        reasons.append("condicao_" + info["condicao"])
    attrs = p.enrichment.get("normalized", {})
    origin, provenance_basis = shopee_provenance.assess(
        row, item, (registry or {}).get(p.external_id), info["condicao"], attrs.get("brand"), now,
        inconsistent=bool(RISK.search(normalize(p.title)) or
                          set(q.conflicts) & {"brand", "gtin", "ean", "condition"}))
    if origin == "contraditoria":
        veto.append("procedencia_contraditoria")
    elif origin == "insuficiente":
        reasons.append("procedencia_insuficiente")
    if not checked.allowed or not link.tracked:
        reasons.append("revalidacao_ou_afiliado")
    if not p.rating:
        reasons.append("sem_nota")
    if not p.seller:
        reasons.append("sem_vendedor")
    if category in (NAMES[6], NAMES[23], NAMES[24], NAMES[26], NAMES[27], NAMES[31]):
        text = normalize(p.title)
        if not re.search(r"\b(?:\d+\s*(?:gb|tb|hz|pol|polegadas|mb)|intel|ryzen|radeon|geforce|rtx|gtx|"
                         r"ps5|xbox series|nintendo switch|playstation 5|full hd|ips|oled)\b", text):
            reasons.append("identificacao_tecnica_fraca")
    if category in (NAMES[11], NAMES[13], NAMES[32]) and not info["tensao"] and "bivolt" not in normalize(p.title):
        reasons.append("tensao_desconhecida")
    if category == NAMES[25] and not info["capacidade"]:
        reasons.append("capacidade_desconhecida")
    priority = PRIORITY.get(category, "fora")
    if priority == "otimo_preco" and (not history.sufficient or p.price > history.minimum):
        reasons.append("sem_minima_historica")
    # A atratividade é independente do desconto e da popularidade.
    interest = round((q.relevance + q.dimensions["content"] + q.dimensions["classification"]
                      + q.dimensions["specifications"]) / 4, 1)
    evidence_ok = {"title", "image"} <= set(q.positive) and public_link(p.image_url, True)
    context = ("description" in q.positive and (q.context[-2] != "unknown" or q.context[3])
               or q.dimensions["specifications"] or (p.sold_count and p.sold_count > 0 and role == "main"))
    if not (evidence_ok and context and q.relevance >= admission.thresholds(cfg.promo_admission)[3]
            and role != "part" and not q.negative):
        reasons.append("documentacao_insuficiente")
    if weak_identity(p.title, category, attrs, q) or (
            category == NAMES[14] and not q.dimensions["specifications"] and not profile.get("model")):
        reasons.append("identificacao_tecnica_fraca")
    critical = (option.kind in ("capacidade", "voltagem", "acessorio_ou_kit", "configuracao_indefinida")
                or bool(set(option.reasons) - {"preco_sem_opcao", "preco_nao_vinculado"})
                or deal.status == "REJECTED")
    if veto:
        status = "rejeitados"
    elif deal.status == "APPROVED" and not reasons:
        status = "elegiveis"
    elif (not critical and sale.status != "evidencia_favoravel" and p.rating and "documentacao_insuficiente" not in reasons
          and not {"capacidade_desconhecida", "tensao_desconhecida", "identificacao_tecnica_fraca"}.intersection(reasons)):
        status = "candidato"
    else:
        status = "revisao"
    _, codes = product_quality.identification(p)
    reliability = sum((bool(p.seller), bool(public_link(p.url)), bool(public_link(p.image_url, True)),
                       bool(item and link.tracked), info["condicao"] == "novo_declarado",
                       bool(option.linked and not risks and not q.conflicts)))
    basis = row.get("_price_basis")
    price_type = (basis if basis in ("cupom", "pagamento", "acessorio") else
                  "faixa_minimo" if item and number(item.get("priceMax")) != p.price else
                  "sem_variantes" if option.linked and option.kind == "sem_variantes" else
                  "variante_especifica" if option.linked else "anuncio_sem_vinculo")
    return dict(id=p.external_id, nome=p.title, imagem=public_link(p.image_url, True), link=public_link(p.url),
                tipo_preco=price_type, moeda=p.currency, observacoes_historicas=history.count,
                historico_suficiente=history.sufficient, link_rastreavel=bool(link.tracked),
                precisao_vendas=sales.precision, volume_informado=sales.value,
                condicao_detalhe=row.get("condition") or info["condicao"],
                fonte_condicao="documento" if row.get("_document") and row.get("condition") else
                               "declaracao" if row.get("condition") else "desconhecida",
                fonte_opcao="documento" if basis else "declaracao" if info["opcoes"] else "desconhecida",
                marketplace=p.source, categoria=category, prioridade=priority, familia=q.context[-2],
                marca=attrs.get("brand"), modelo=attrs.get("model"), pista_textual=" ".join(codes),
                preco=p.price, maximo=number(item.get("priceMax")) if item else None, nota=signals.rating,
                avaliacoes=signals.review_count.exact, vendas=p.sold_count, vendedor=p.seller,
                nota_loja=number(row.get("shop_rating")), condicao=info["condicao"],
                qualidade_produto=q.apparent, documental=q.score, desejabilidade=interest,
                popularidade=popularity, confiabilidade_anuncio=round(reliability * 100 / 6, 1), cobertura=q.coverage,
                oportunidade=sale.status, desconto_historico=sale.historical_pct, dias=history.days,
                ranking=score.total, confianca=trust.total, admissao=deal.status,
                origem="API" if item else "CSV", evidencias=" ".join(q.positive + trust.used),
                procedencia=origin, fundamento_procedencia=provenance_basis,
                publicacao="bloqueada" if veto else "elegivel" if status == "elegiveis" else "revisao",
                variante=option.kind, preco_vinculado=option.linked, publicavel=status == "elegiveis",
                candidato=status in ("candidato", "elegiveis"), prioritario=False,
                decisao=status, vetos=" ".join(dict.fromkeys(veto)),
                motivos=" ".join(dict.fromkeys(veto + reasons)) or sale.status)


def diverse(rows, limit):
    groups = defaultdict(deque)
    for r in sorted(rows, key=lambda x: (-(x["ranking"] if x["decisao"] == "elegiveis" else 0),
                                         -x["desejabilidade"], -x["documental"], -x["confianca"],
                                         -x["ranking"], x["id"])):
        groups[r["categoria"]].append(r)
    output, seen = [], set()
    while groups and len(output) < limit:
        for key in sorted(list(groups), key=lambda k: DEFAULT.index(groups[k][0]["prioridade"])
                          if groups[k][0]["prioridade"] in DEFAULT else len(DEFAULT)):
            row = groups[key].popleft()
            if not groups[key]:
                del groups[key]
            token = normalize(row["nome"]).strip()
            if token not in seen:
                output.append(row)
                seen.add(token)
            if len(output) == limit:
                break
    return output


def prioritize(results, limit=50, previous=None):
    """Uma lista de trabalho limitada, independente do total de candidatos."""
    previous = previous or {}
    pool = []
    for r in results.values():
        r["prioritario"] = False
        if r["decisao"] not in ("monitorar", "candidato"):
            continue
        r["decisao"] = "candidato"
        if (r["vendedor"] and r["condicao"] == "novo_declarado" and not r["vetos"]
                and r["variante"] in ("unica", "bivolt")
                and "description" in r["evidencias"].split()
                and (r["familia"] != "unknown" or r["modelo"] or r["marca"])
                and "revalidacao_inconclusiva" not in r["motivos"]):
            pool.append(r)
    if type(limit) is not int or not 0 <= limit <= 10000:
        raise ValueError("limite de monitoramento")
    selected = diverse(pool, limit)
    selected.sort(key=lambda r: previous.get(r["id"], ""))
    for r in selected:
        r.update(prioritario=True, decisao="monitorar")
    return selected


def candidate_record(r):
    fields = ("id", "marketplace", "categoria", "nome", "variante", "preco", "preco_vinculado",
              "desejabilidade", "confiabilidade_anuncio", "oportunidade", "confianca", "decisao",
              "procedencia", "fundamento_procedencia", "publicacao",
              "publicavel", "candidato", "prioritario", "motivos")
    return {k: r[k] for k in fields}


def query_candidates(results, *, category=None, decision=None, priority=None, publishable=None, provenance=None,
                     reason=None, offset=0, limit=20):
    """Consulta interna, paginada e sem os links de afiliado ou dados de sessão."""
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("paginacao")
    matches = [r for r in results.values()
               if (category is None or r["categoria"] == category)
               and (decision is None or r["decisao"] == decision)
               and (priority is None or r["prioritario"] == priority)
               and (publishable is None or r["publicavel"] == publishable)
               and (provenance is None or r["procedencia"] == provenance)
               and (reason is None or reason in r["motivos"].split())]
    matches.sort(key=lambda r: (-r["desejabilidade"], -r["confiabilidade_anuncio"], r["id"]))
    return {"total": len(matches), "items": [candidate_record(r) for r in matches[offset:offset + limit]]}
