"""Local, supervised Mercado Livre link exchange. No browser session or transport."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from urllib.parse import parse_qsl, urlsplit

from destinations import allowed_url
from kw_link_batch import ConversionRequest, match, prepare
from kw_link_import import import_batch
from kw_link_registry import LinkRegistry

VERSION = 1
MAX_ROWS = 20
MAX_FILE = 256 * 1024
BATCH_TTL = timedelta(hours=24)
LINK_TTL = timedelta(days=7)
FRESHNESS = timedelta(minutes=30)
PREFIX = "kw:ml-bridge:"
SOURCE = "mercadolivre"
ATTESTATION = "Operador conferiu anúncio, opção e link no gerador oficial; comissão não verificada."
HOSTS = {"www.mercadolivre.com.br", "mercadolivre.com.br", "produto.mercadolivre.com.br"}


class BridgeError(ValueError):
    """Safe operator-facing error; never interpolates URLs or secrets."""


def account_check(account, tool):
    if (not isinstance(account, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", account)
            or not isinstance(tool, str) or not re.fullmatch(r"[0-9]{1,20}", tool)):
        raise BridgeError("Etiqueta ou matt_tool inválido")


def original_identity(url):
    if (not isinstance(url, str) or len(url) > 1200 or not allowed_url(SOURCE, url)
            or re.search(r"%(?![0-9a-fA-F]{2})", url)):
        raise BridgeError("URL original inválida")
    p = urlsplit(url)
    if p.netloc not in HOSTS or p.username or p.fragment:
        raise BridgeError("Use URL direta do anúncio ou catálogo, sem fragmento")
    params = parse_qsl(p.query, keep_blank_values=True, max_num_fields=50)
    if any(re.search(r"(?i)^(?:matt_.*|ref|.*token.*|.*secret.*|.*cookie.*|.*session.*|.*password.*|.*signature.*|.*auth.*)$", k)
           or re.search(r"(?i)https?://", v) for k, v in params):
        raise BridgeError("Use o link original, sem parâmetros de afiliação ou sessão")
    # A catalog ID identifies a product family, not necessarily the offer/seller.
    catalog = re.fullmatch(r"(?:/[^/]+)?/p/(MLB[0-9]{1,20})/?", p.path)
    listing = re.fullmatch(r"/(MLB)-?([0-9]{1,20})(?:-[^/]+)?/?", p.path)
    if catalog and p.hostname != "produto.mercadolivre.com.br":
        return catalog[1], "catalog"
    if listing and p.hostname == "produto.mercadolivre.com.br":
        return listing[1] + listing[2], "listing"
    raise BridgeError("URL não identifica anúncio direto ou catálogo do ML")


def affiliate_check(url, account, tool):
    account_check(account, tool)
    if (not isinstance(url, str) or len(url) > 1200 or not allowed_url(SOURCE, url, affiliate=True)
            or re.search(r"%(?![0-9a-fA-F]{2})", url)):
        raise BridgeError("Link oficial inválido")
    p = urlsplit(url)
    if (p.netloc not in {"www.mercadolivre.com.br", "mercadolivre.com.br"}
            or p.path.rstrip("/") != "/social/" + account or p.fragment):
        raise BridgeError("Use o link social completo da sua etiqueta; link curto não conferível")
    pairs = parse_qsl(p.query, keep_blank_values=True, max_num_fields=10)
    q = dict(pairs)
    if (len(pairs) != len(q) or set(q) - {"matt_word", "matt_tool", "forceInApp", "ref"}
            or q.get("matt_word") != account or q.get("matt_tool") != tool
            or not re.fullmatch(r"[A-Za-z0-9+/=_-]{12,1100}", q.get("ref", ""))
            or ("forceInApp" in q and q["forceInApp"] not in {"true", "false"})):
        raise BridgeError("Etiqueta, ferramenta ou referência oficial divergente")
    # Only a syntactic/account check. The opaque ref is never decoded or generated.
    return url


def request_for(url, account):
    external_id, kind = original_identity(url)
    fields = [SOURCE, external_id, url, account]
    request_id = sha256(json.dumps(fields, ensure_ascii=True).encode()).hexdigest()
    return ConversionRequest(request_id, *fields), kind


def eligible(product, now):
    try:
        external_id, kind = original_identity(product.url)
        return (product.source == SOURCE and kind == "listing" and product.external_id == external_id
                and product.is_valid() and math.isfinite(product.price)
                and not product.cached and not product.refresh_failed
                and product.fetched_at.utcoffset() is not None
                and now - FRESHNESS <= product.fetched_at <= now)
    except (ValueError, TypeError, AttributeError, OverflowError):
        return False


def snapshot(product):
    """Bind operator's conversion to the observed listing/seller/option context."""
    value = [product.external_id, product.url, product.title, product.seller, product.identity,
             asdict(product.availability) if product.availability else None,
             product.price, product.fetched_at.isoformat()]
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def make_batch(account, tool, now, *, urls=(), products=(), registry=None):
    account_check(account, tool)
    if now.utcoffset() is None:
        raise BridgeError("Data sem fuso")
    rows = []
    by_id = {}
    identities = set()
    for url in urls:
        if not url.strip():
            continue
        req, kind = request_for(url.strip(), account)
        if req.request_id in by_id:
            continue
        if (kind, req.external_id) in identities:
            raise BridgeError("Mesmo identificador com URLs diferentes")
        identities.add((kind, req.external_id))
        by_id[req.request_id] = req
        rows.append(dict(asdict(req), kind=kind, snapshot=None, title=None, price=None, seller=None))
    if len(rows) > MAX_ROWS:
        raise BridgeError("Lote excede 20 URLs distintas")
    if not rows:
        products = tuple(products)
        # Ambiguous listing identity is never exported, even if one row is fresh.
        counts = {}
        for p in products:
            if p.source == SOURCE:
                counts[p.external_id] = counts.get(p.external_id, 0) + 1
        for product in sorted(products, key=lambda p: p.fetched_at.isoformat(), reverse=True):
            if not eligible(product, now) or counts.get(product.external_id) != 1:
                continue
            if registry is not None and registry.lookup(product, account, now):
                continue
            req, = prepare([product], account)
            rows.append(dict(asdict(req), kind="listing", snapshot=snapshot(product),
                             title=product.title, price=product.price, seller=product.seller))
            if len(rows) == MAX_ROWS:
                break
    return dict(version=VERSION, batch_id=secrets.token_hex(16), account=account, tool=tool,
                created_at=now.isoformat(), requests=rows)


def validate_batch(batch, now):
    if not isinstance(batch, dict) or set(batch) != {"version", "batch_id", "account", "tool", "created_at", "requests"}:
        raise BridgeError("Formato de lote inválido")
    if type(batch["version"]) is not int or batch["version"] != VERSION or not re.fullmatch(
            r"[a-f0-9]{32}", str(batch["batch_id"])):
        raise BridgeError("Versão ou ID inválido")
    account_check(batch["account"], batch["tool"])
    created = datetime.fromisoformat(batch["created_at"])
    if created.utcoffset() is None or not now - BATCH_TTL <= created <= now:
        raise BridgeError("Lote expirado ou data inválida")
    rows = batch["requests"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise BridgeError("Lote deve ter 1 a 20 itens")
    requests = []
    ids = set()
    identities = set()
    for row in rows:
        fields = {"request_id", "source", "external_id", "original_url", "account",
                  "kind", "snapshot", "title", "price", "seller"}
        if not isinstance(row, dict) or set(row) != fields:
            raise BridgeError("Item inválido")
        req, kind = request_for(row["original_url"], batch["account"])
        if (any(row[k] != v for k, v in asdict(req).items()) or row["kind"] != kind
                or req.request_id in ids or (kind, req.external_id) in identities):
            raise BridgeError("Identidade ou URL alterada")
        if row["snapshot"] is not None and (kind != "listing" or not isinstance(row["snapshot"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", row["snapshot"])):
            raise BridgeError("Observação inválida")
        ids.add(req.request_id)
        identities.add((kind, req.external_id))
        requests.append(req)
    return tuple(requests)


def validate_response(batch, answer, now):
    requests = validate_batch(batch, now)
    if (not isinstance(answer, dict) or set(answer) != {"version", "batch_id", "responses"}
            or type(answer["version"]) is not int or answer["version"] != VERSION
            or answer["batch_id"] != batch["batch_id"] or not isinstance(answer["responses"], list)
            or not 1 <= len(answer["responses"]) <= len(requests)):
        raise BridgeError("Resposta não corresponde ao lote")
    responses = []
    for item in answer["responses"]:
        if (not isinstance(item, dict)
                or set(item) != {"request_id", "source", "external_id", "original_url", "account",
                                 "affiliate_url", "confirmed"}
                or item["confirmed"] is not True):
            raise BridgeError("Conferência individual obrigatória")
        affiliate_check(item["affiliate_url"], batch["account"], batch["tool"])
        row = {k: v for k, v in item.items() if k != "confirmed"}
        row["evidence"] = ATTESTATION
        responses.append(row)
    matched, pending = match(requests, responses)
    return requests, responses, matched, pending


class _RegistryBuffer:
    key = staticmethod(LinkRegistry.key)

    def __init__(self):
        self.rows = []

    def put_many(self, entries):
        self.rows = [(key, LinkRegistry._serialize(evidence)) for key, evidence in entries]


def save_response(store, batch, answer, now):
    requests, responses, matched, pending = validate_response(batch, answer, now)
    snapshots = {r["request_id"]: r["snapshot"] for r in batch["requests"]}
    batch_key = PREFIX + "batch:" + batch["batch_id"]
    buffer = _RegistryBuffer()
    products = store.load_backlog()
    registered = []
    for request in requests:
        if request.request_id not in matched or not snapshots[request.request_id]:
            continue
        candidates = [p for p in products if p.source == SOURCE and p.external_id == request.external_id]
        if (len(candidates) == 1 and eligible(candidates[0], now)
                and snapshot(candidates[0]) == snapshots[request.request_id]):
            registered.append((request, candidates[0]))
    if registered:
        registered_ids = {r.request_id for r, _ in registered}
        import_batch(buffer, [r for r, _ in registered],
                     [r for r in responses if r["request_id"] in registered_ids],
                     [p for _, p in registered], batch["account"], now, now + LINK_TTL)
    else:
        registered_ids = set()
    digest = sha256(json.dumps(answer, sort_keys=True).encode()).hexdigest()
    summary = dict(received=len(matched), registered=len(registered_ids),
                   awaiting_catalog=len(matched) - len(registered_ids), unmatched=len(pending),
                   publication=False)
    with store.conn:
        store.conn.execute("BEGIN IMMEDIATE")
        prior = store.get_kv(batch_key)
        if prior:
            if json.loads(prior)["digest"] != digest:
                raise BridgeError("Lote já importado; crie novo lote para itens restantes")
            return dict(json.loads(prior)["summary"], replay=True)
        entries = list(buffer.rows)
        for req in requests:
            if req.request_id not in matched:
                continue
            url = matched[req.request_id]
            url_key = PREFIX + "url:" + sha256(url.encode()).hexdigest()
            owner = store.get_kv(url_key)
            if owner and owner != req.request_id:
                raise BridgeError("Link oficial já associado a outra solicitação")
            entries.append((url_key, req.request_id))
            record = dict(asdict(req), affiliate_url=url, batch_id=batch["batch_id"],
                          state="registered" if req.request_id in registered_ids else "awaiting_catalog",
                          observed_at=now.isoformat(), expires_at=(now + LINK_TTL).isoformat(),
                          evidence=ATTESTATION, publication=False)
            entries.append((PREFIX + "link:" + req.request_id, json.dumps(record, ensure_ascii=True)))
        entries.append((batch_key, json.dumps(dict(digest=digest, summary=summary))))
        store.conn.executemany("INSERT INTO kv(key,value) VALUES (?,?) "
                               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", entries)
    return summary


def read_json(path):
    with Path(path).open("rb") as f:
        raw = f.read(MAX_FILE + 1)
    if len(raw) > MAX_FILE:
        raise BridgeError("Arquivo excede 256 KiB")
    def unique(pairs):
        result = {}
        for key, val in pairs:
            if key in result:
                raise BridgeError("Campo JSON repetido")
            result[key] = val
        return result
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)


def write_json(path, payload):
    raw = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(raw) > MAX_FILE:
        raise BridgeError("Lote excede limite de arquivo")
    with Path(path).open("xb") as f:
        f.write(raw)


def read_urls(path):
    with Path(path).open("rb") as f:
        raw = f.read(MAX_FILE + 1)
    if len(raw) > MAX_FILE:
        raise BridgeError("Arquivo excede limite")
    return raw.decode("utf-8-sig").splitlines()


def status(store, now):
    from collections import Counter
    counts = Counter()
    for (raw,) in store.conn.execute("SELECT value FROM kv WHERE key >= ? AND key < ?",
                                     (PREFIX + "link:", PREFIX + "link;")):
        row = json.loads(raw)
        state = "expired" if datetime.fromisoformat(row["expires_at"]) <= now else row["state"]
        counts[state] += 1
    return dict(states=dict(counts), publication=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="Banco existente; padrão DB_PATH do projeto")
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="Cria lote local sem acessar a rede")
    prep.add_argument("--account", required=True)
    prep.add_argument("--tool", required=True)
    prep.add_argument("--out", type=Path, required=True)
    mode = prep.add_mutually_exclusive_group()
    mode.add_argument("--urls", type=Path, help="Arquivo UTF-8, uma URL direta por linha")
    mode.add_argument("--interactive", action="store_true", help="Cole URLs; linha vazia encerra")
    imp = sub.add_parser("import", help="Importa apenas linhas conferidas; não publica")
    imp.add_argument("--batch", required=True, type=Path)
    imp.add_argument("--response", required=True, type=Path)
    sub.add_parser("status", help="Conta links locais sem exibir URLs")
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    try:
        if args.command == "prepare" and (args.urls or args.interactive):
            urls = read_urls(args.urls) if args.urls else []
            if args.interactive:
                print("Cole uma URL original por linha. Finalize com uma linha vazia.")
                while (line := input().strip()):
                    urls.append(line)
                    if len(urls) > MAX_ROWS:
                        raise BridgeError("Lote excede 20 linhas")
            if not any(x.strip() for x in urls):
                raise BridgeError("Nenhuma URL informada")
            batch = make_batch(args.account, args.tool, now, urls=urls)
            write_json(args.out, batch)
            print(json.dumps(dict(requests=len(batch["requests"]), publication=False)))
            return 0
        from config import Settings
        from main import InstanceLock
        from storage import SeenStore
        db = args.db or Path(Settings.from_env(read_only=True).db_path)
        if not db.is_file() or db.is_symlink():
            raise BridgeError("Banco existente não encontrado. Confira DB_PATH ou use --db")
        lock = InstanceLock(str(db) + ".lock")
        if not lock.acquire():
            raise BridgeError("Banco ocupado; pause o bot antes de importar")
        try:
            with SeenStore(str(db)) as store:
                if args.command == "prepare":
                    batch = make_batch(args.account, args.tool, now, products=store.load_backlog(),
                                       registry=LinkRegistry(store))
                    if not batch["requests"]:
                        raise BridgeError("Nenhum anúncio recente no backlog; use --interactive para URLs originais")
                    write_json(args.out, batch)
                    result = dict(requests=len(batch["requests"]), publication=False)
                elif args.command == "import":
                    result = save_response(store, read_json(args.batch), read_json(args.response), now)
                else:
                    result = status(store, now)
        finally:
            lock.release()
        print(json.dumps(result))
        return 0
    except (ValueError, TypeError, KeyError, EOFError, OSError, sqlite3.Error, RuntimeError) as exc:
        # Errors from JSON/config can contain private values. Never echo their contents.
        print("Operação interrompida: " + (str(exc) if isinstance(exc, BridgeError) else type(exc).__name__), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
