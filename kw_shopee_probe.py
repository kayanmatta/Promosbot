"""Read-only Shopee diagnostic, deliberately separate from commercial products.

This is a bounded laboratory-style sample, not the persistent discovery
scheduler. Never hands Product, links, observations or decisions to the bot.
"""
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
import os

from config import ROOT, load_dotenv
from utils import redact

ROUTES = (("recomendados", "listType:0"), ("populares", "listType:2,sortType:2"))
MAX_ROWS = 20


def run(settings, *, environ=None, transport=None, now=None):
    if not settings.shopee_api_enabled:
        return dict(state="desativada", requests=0, sample=[], publication=False)

    from tools import shopee_api_lab as lab
    from shopee_curation import api_row, diverse, evaluate

    env = dict(os.environ if environ is None else environ)
    if environ is None:
        try:
            load_dotenv(ROOT / ".env", env, read_only=True)
        except (ValueError, OSError):
            return dict(state="configuracao_invalida", requests=0, sample=[], publication=False)
    if env.get("SHOPEE_API_ENABLED", "").strip().lower() != "true":
        return dict(state="desativada", requests=0, sample=[], publication=False)

    # No repeated calls, mutations or pagination in this diagnostic.
    env["SHOPEE_API_MAX_RETRIES"] = "0"
    try:
        c = lab.Client(env, limit=len(ROUTES), transport=transport or lab.post)
    except (lab.Stop, ValueError, TypeError, ArithmeticError):
        return dict(state="configuracao_invalida", requests=0, sample=[], publication=False)

    items, conflicts, routes = {}, set(), {}
    invalid = duplicates = 0
    stop_codes = {"http_401", "http_403", "http_429", "limite_remoto",
                  "autenticacao", "transporte", "orcamento", "cadencia_lenta",
                  "resposta_excessiva", "relogio"}
    for name, args in ROUTES:
        if c.count >= c.limit:
            break
        query = f"{{productOfferV2({args},page:1,limit:{MAX_ROWS}){{nodes{{{lab.PRODUCT}}} pageInfo{{hasNextPage}}}}}}"
        try:
            data = c.call(name, query)
        except lab.Stop as exc:
            code = str(exc)
            routes[name] = code if code in stop_codes else "falha_api"
            break
        except (TypeError, ValueError, ArithmeticError, OSError):
            routes[name] = "resposta_invalida"
            break
        event = c.events.get(name)
        if event != "ok":
            routes[name] = event if event in {"graphql", "acesso", "resposta_invalida",
                                               "http_400", "http_500", "http_502", "http_503", "http_504"} else "falha_api"
            if event == "acesso":
                break
            continue
        page = data.get("productOfferV2")
        rows = page.get("nodes") if isinstance(page, dict) else None
        page_info = page.get("pageInfo", {}) if isinstance(page, dict) else None
        if (not isinstance(rows, list) or len(rows) > MAX_ROWS
                or not isinstance(page_info, dict)
                or type(page_info.get("hasNextPage", False)) is not bool):
            routes[name] = "resposta_invalida"
            continue
        routes[name] = "ok"
        for item in rows:
            key = lab.identifier(item.get("itemId")) if isinstance(item, dict) else None
            if not key:
                invalid += 1
                continue
            if key in items:
                duplicates += 1
                if any(items[key].get(field) != item.get(field)
                       for field in ("shopId", "productName", "priceMin", "priceMax", "productLink")):
                    conflicts.add(key)
            else:
                items[key] = item

    cfg = replace(settings, admission_mode="active", require_affiliate=True)
    instant = now or datetime.now(timezone.utc)
    results = []
    for key, item in items.items():
        if key in conflicts:
            continue
        try:
            row = api_row(item, {})
            result = evaluate(row, cfg, instant, {}, item)
            results.append(result)
        except (ValueError, TypeError, ArithmeticError, LookupError, AttributeError):
            invalid += 1
    # Do not leak original/affiliate links, sellers, raw responses or credentials.
    secrets = (*settings.secrets(), env.get("SHOPEE_API_APP_ID", ""), env.get("SHOPEE_API_SECRET", ""))
    sample = []
    for r in diverse([r for r in results if r["decisao"] != "rejeitados"], 10):
        title = "".join(ch if ch.isprintable() else " " for ch in r["nome"])
        sample.append(dict(id=r["id"], title=redact(" ".join(title.split()), secrets)[:100],
                           category=r["categoria"], minimum=r["preco"], maximum=r["maximo"],
                           decision="revisao", publication=False))
    success = sum(v == "ok" for v in routes.values())
    state = "partial" if success and success != len(routes) else "ok" if success else "error"
    return dict(state=state, requests=c.count, routes=routes, unique=len(items),
                valid=len(results), conflicts=len(conflicts), duplicates=duplicates, invalid=invalid,
                decisions=dict(Counter(r["decisao"] for r in results)),
                categories=dict(Counter(r["categoria"] for r in results if r["decisao"] != "rejeitados")),
                sample=sample, publication=False)


def show(report):
    """Explicit scope: these are candidates, never products in the send queue."""
    print("\nShopee — amostra API (descoberta isolada, sem envio)")
    print(f"Estado: {report['state']} | consultas: {report['requests']}")
    if "unique" not in report:
        return
    print(f"Rotas: {report['routes']}")
    print(f"IDs únicos: {report['unique']} | avaliados: {report['valid']} | "
          f"conflitos: {report['conflicts']} | inválidos: {report['invalid']}")
    print(f"Curadoria: {report['decisions']}")
    print(f"Categorias sem veto: {report['categories']}")
    for row in report["sample"]:
        print(f"  {row['id']} | R$ {row['minimum']:.2f} a {row['maximum']:.2f} | "
              f"{row['category']} | {row['title']} | REVISÃO")
    print("Preços informados pela API, sem comprovação de variante/estoque ou economia real.")
    print("Não execute esta amostra junto ao agendador: o laboratório tem orçamento independente.")
    print("Para descoberta contínua e orçamento compartilhado, use python -m admin.kw_discovery --watch.")
