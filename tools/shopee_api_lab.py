"""Laboratório explícito da Shopee BR. Nunca importado pelo motor."""
import argparse
import csv
import hashlib
import http.client
import json
import os
import re
import time
from collections import Counter
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from config import ROOT, load_dotenv
from destinations import allowed_url

HOST = "open-api.affiliate.shopee.com.br"
URL = f"https://{HOST}/graphql"
TARGETS = ("22998822624", "50456237761", "22998544792", "41134996251")
PRODUCT = "itemId productName shopId shopName shopType sales ratingStar priceMin priceMax priceDiscountRate productCatIds commissionRate sellerCommissionRate shopeeCommissionRate commission imageUrl productLink offerLink periodStartTime periodEndTime"
SHOP = "shopId shopName shopType ratingStar commissionRate remainingBudget sellerCommCoveRatio periodStartTime periodEndTime"
OFFER = "offerName offerType categoryId collectionId originalLink offerLink commissionRate periodStartTime periodEndTime"
FEED = "datafeedId datafeedName referenceId description totalCount date feedMode"
SUBS = ["whatsapp", "global01", "fones", "laboratorio", "test001"]
MAX_BYTES = 2_000_000


class Stop(Exception):
    """Somente códigos internos constantes."""


def payload(query):
    return json.dumps({"query": query}, ensure_ascii=False, separators=(",", ":")).encode()


def signature(app, timestamp, body, secret):
    return hashlib.sha256(f"{app}{timestamp}".encode() + body + secret.encode()).hexdigest()


def post(body, headers, timeout):
    conn = http.client.HTTPSConnection(HOST, timeout=timeout)
    try:
        conn.request("POST", "/graphql", body, headers)
        response = conn.getresponse()
        request_id = response.getheader("X-Request-ID")
        if response.status != 200:
            return response.status, {}, request_id
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise Stop("resposta_excessiva")
        date = response.getheader("Date")
        if date and abs(parsedate_to_datetime(date).timestamp() - time.time()) > 600:
            raise Stop("relogio")
        return 200, json.loads(raw), request_id
    finally:
        conn.close()


def error_codes(errors):
    """Apenas códigos numéricos GraphQL. Nunca retornar mensagens da origem."""
    codes = set()
    for err in errors[:8] if isinstance(errors, list) else ():
        extra = err.get("extensions") if isinstance(err, dict) else None
        code = str(extra.get("code")) if isinstance(extra, dict) else ""
        if re.fullmatch("[0-9]{3,6}", code):
            codes.add(code)
    return sorted(codes)


def issue(errors):
    text = str(errors).lower()
    if any(k in text for k in ("rate limit", "rate_limit", "ratelimit", "too many", "quota",
                               "10030", "throttl", "429", "too frequent", "limite de requisi")):
        raise Stop("limite_remoto")
    if any(k in text for k in ("signature", "credential", "unauthenticated", "timestamp", "authentication", "10020")):
        raise Stop("autenticacao")
    if any(k in text for k in ("permission", "denied", "forbidden", "unauthorized")):
        return "acesso"
    return "graphql"


class Client:
    def __init__(self, env, limit=100, transport=post):
        def value(key, default=""):
            return env.get("SHOPEE_API_" + key, default).strip()

        self.app, self.secret = value("APP_ID"), value("SECRET")
        if not re.fullmatch("[0-9]+", self.app) or not self.secret or value("URL", URL) != URL:
            raise Stop("configuracao")
        self.limit = min(100, limit, int(value("HOURLY_BUDGET", "100")), int(value("RATE_LIMIT", "8000")))
        self.timeout = min(60, float(value("TIMEOUT", "15")))
        self.retries = min(2, int(value("MAX_RETRIES", "0")))
        if min(self.limit, self.timeout) <= 0 or self.retries < 0:
            raise Stop("limites")
        self.interval = max(0.5, 3600 / min(8000, int(value("RATE_LIMIT", "8000"))))
        self.transport = transport
        self.count = 0
        self.next = 0
        self.events = {}
        self.codes = {}
        self.auth = False
        self.report_started = False

    def call(self, label, query):
        body = payload(query)
        single = query.lstrip().startswith("mutation") or "conversionReport" in query
        if "conversionReport" in query:
            if self.report_started:
                raise Stop("consulta_inicial_unica")
            self.report_started = True
        for attempt in range(1 if single else self.retries + 1):
            if self.count >= self.limit:
                raise Stop("orcamento")
            delay = self.next - time.monotonic()
            if delay > 60:
                raise Stop("cadencia_lenta")
            if delay > 0:
                time.sleep(delay)
            stamp = int(time.time())
            digest = signature(self.app, stamp, body, self.secret)
            headers = {"Content-Type": "application/json",
                       "Authorization": f"SHA256 Credential={self.app}, Timestamp={stamp}, Signature={digest}"}
            self.count += 1
            self.next = time.monotonic() + self.interval
            self.events[label] = "interrompida"
            try:
                status, obj, _ = self.transport(body, headers, self.timeout)
            except (OSError, http.client.HTTPException):
                status, obj = 0, {}
            except (ValueError, TypeError, RecursionError):
                self.events[label] = "resposta_invalida"
                return {}
            if status in (401, 403, 429):
                raise Stop(f"http_{status}")
            if status != 200:
                self.events[label] = f"http_{status}" if status else "transporte"
                if status in (0, 502, 503, 504) and not single and attempt < self.retries:
                    time.sleep(2 ** attempt)
                    continue
                if not status:
                    raise Stop("transporte")
                return {}
            if not isinstance(obj, dict) or obj.get("errors") or not isinstance(obj.get("data"), dict):
                self.codes[label] = error_codes(obj.get("errors") if isinstance(obj,dict) else None)
                self.events[label] = issue(obj.get("errors") if isinstance(obj, dict) else None)
                return {}
            self.auth = True
            self.events[label] = "ok"
            return obj["data"]


def client(limit):
    env = dict(os.environ)
    load_dotenv(ROOT / ".env", env, read_only=True)
    return Client(env, limit)


def number(v):
    try:
        d = Decimal(str(v))
        if d.is_finite() and abs(d) <= 10**16:
            return float(d)
    except InvalidOperation:
        pass
    return None


def identifier(v):
    return str(v) if re.fullmatch("[1-9][0-9]{0,18}", str(v)) else None


def original(link, item):
    if not allowed_url("shopee", link):
        return False
    u = urlsplit(link)
    return (u.hostname in ("shopee.com.br", "www.shopee.com.br") and not u.query and not u.fragment
            and bool(re.fullmatch(rf"/(?:product/\d+/|[^/]+-i\.\d+\.){item}/?", u.path)))


def short(link):
    if not allowed_url("shopee", link):
        return False
    u = urlsplit(link)
    return u.hostname in ("shope.ee", "s.shopee.com.br") and bool(re.fullmatch(r"/[A-Za-z0-9_-]+/?", u.path))


def local():
    found = {}
    for p in (ROOT / "feeds").glob("*.csv"):
        if p.is_symlink() or p.stat().st_size not in (22249357, 198213822):
            continue
        with p.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("itemid") in TARGETS:
                    found[row["itemid"]] = row
    return found


def compare(row, item, csv_row):
    result = {k: number(row.get(k)) for k in "priceMin priceMax priceDiscountRate ratingStar sales".split()}
    result.update({k: number(csv_row.get(k)) for k in "price sale_price discount_percentage item_rating".split()})
    for key, col in (("productName", "title"), ("shopName", "shop_name"), ("productLink", "product_link"),
                     ("offerLink", "product_short link")):
        if row.get(key) and csv_row.get(col):
            result[key + "_igual"] = row[key].strip() == csv_row[col].strip()
    result["original_valido"] = original(row.get("productLink"), item)
    result["afiliado_dominio"] = allowed_url("shopee", row.get("offerLink"), affiliate=True)
    return result


def profile(rows, fields):
    return {k: [sum(k in r for r in rows), sum(r.get(k) not in (None, "", []) for r in rows)]
            for k in fields.split()}


def page(c, out, label, op, fields, args, limit=5, pages=1):
    rows = []
    for i in range(1, min(pages, 2) + 1):
        name = label if i == 1 else label + "_2"
        q = f"{{{op}({args},page:{i},limit:{limit}){{nodes{{{fields}}} pageInfo{{hasNextPage}}}}}}"
        data = c.call(name, q).get(op) or {}
        batch = data.get("nodes") or []
        more = (data.get("pageInfo") or {}).get("hasNextPage")
        out[name] = [len(batch), more is True]
        rows.extend(batch)
        if not batch or more is not True:
            break
    return rows


def products(c, out, refs):
    rows, links = [], []
    out["alvos"] = {}
    for item in TARGETS:
        batch = page(c, out, item, "productOfferV2", PRODUCT, "itemId:" + item)
        rows.extend(batch)
        for r in batch:
            if str(r.get("itemId")) == item:
                out["alvos"][item] = compare(r, item, refs.get(item, {}))
                if original(r.get("productLink"), item):
                    links.append(r["productLink"])
                break
    for label, args, n in (("recomendados", "listType:0", 10), ("desempenho", "listType:2", 20),
                           ("busca", 'keyword:"JBL"', 5), ("vendas", 'sortType:2', 10)):
        batch = page(c, out, label, "productOfferV2", PRODUCT, args, n, 2 if label == "recomendados" else 1)
        rows.extend(batch)
        if label == "vendas":
            counts = [number(r.get("sales")) for r in batch]
            if len(counts) > 1 and None not in counts:
                out["ordem_decrescente"] = counts == sorted(counts, reverse=True)
    cat = next((identifier(v) for r in rows for v in reversed(r.get("productCatIds") or []) if identifier(v)), None)
    if cat:
        batch = page(c, out, "categoria", "productOfferV2", PRODUCT, "productCatId:" + cat)
        out["categoria_coerente"] = sum(cat in map(str, r.get("productCatIds") or []) for r in batch)
        rows.extend(batch)
    out["intervalos_invalidos"] = sum(number(r.get("priceMin")) is None or number(r.get("priceMax")) is None
                                      or not 0 < number(r["priceMin"]) <= number(r["priceMax"]) for r in rows)
    out["produtos"] = profile(rows, PRODUCT)
    for r in rows:
        item = identifier(r.get("itemId"))
        if item and original(r.get("productLink"), item) and r["productLink"] not in links:
            links.append(r["productLink"])
    return rows, links


def discovery(c, out, products_found):
    offers = page(c, out, "campanhas", "shopeeOfferV2", OFFER, "sortType:1", 20, 2)
    out["campanha_campos"] = profile(offers, OFFER)
    out["temas"] = {term: sum(term in str(r.get("offerName")).casefold() for r in offers)
                    for term in ("relâmpago", "flash sale", "super ofertas", "cupom", "cupons", "especial")}
    shops = []
    for label, args in [("oficiais", "shopType:[1]"), ("populares", "sortType:3")]:
        shops.extend(page(c, out, label, "shopOfferV2", SHOP, args))
    branded = []
    for brand in ("JBL", "Logitech", "Kingston", "Electrolux", "Tramontina", "Nike", "Adidas"):
        branded.extend(page(c, out, brand, "shopOfferV2", SHOP, f'keyword:"{brand}"'))
    shops = branded + shops
    sid = next((identifier(r.get("shopId")) for r in shops + products_found if identifier(r.get("shopId"))), None)
    if sid:
        sellers = page(c, out, "loja_id", "shopOfferV2", SHOP, "shopId:" + sid)
        out["mesma_loja"] = sum(str(r.get("shopId")) == sid for r in sellers)
        items = page(c, out, "por_loja", "productOfferV2", "itemId shopId sales", "shopId:" + sid)
        out["vendedor_coerente"] = sum(str(r.get("shopId")) == sid for r in items)
    out["lojas"] = profile(shops, SHOP)


def shorten(c, out, links):
    for i, link in enumerate(links[:2]):
        name = f"curto_{i}"
        q = 'mutation{generateShortLink(input:{originUrl:' + json.dumps(link) + ',subIds:' + json.dumps(SUBS) + '}){shortLink}}'
        data = c.call(name, q).get("generateShortLink") or {}
        out[name] = short(data.get("shortLink"))


def reports(c, out):
    now = int(time.time()) - 60
    q = ("{conversionReport(purchaseTimeStart:%d,purchaseTimeEnd:%d,limit:5)"
         "{nodes{utmContent conversionId netCommission orders{orderStatus items{modelId fraudStatus}}}}}" % (now-86400, now))
    result = c.call("conversoes", q).get("conversionReport")
    if result is not None:
        nodes = result.get("nodes") or []
        orders = [o for r in nodes for o in r.get("orders") or []]
        items = [i for o in orders for i in o.get("items") or []]
        out["relatorio"] = [len(nodes), profile(nodes, "utmContent conversionId netCommission orders"),
                            profile(orders, "orderStatus items"), profile(items, "modelId fraudStatus")]


def feeds(c, out):
    for mode in ("FULL", "DELTA"):
        data = c.call(mode, "{listItemFeeds(feedMode:" + mode + "){feeds{" + FEED + "}}}")
        result = (data.get("listItemFeeds") or {}).get("feeds")
        if not isinstance(result, list):
            continue
        out[mode] = [len(result), profile(result, FEED), []]
        for i, feed in enumerate(result[:2]):
            ref = feed.get("datafeedId")
            if not isinstance(ref, str) or not ref or len(ref) > 512:
                continue
            label = mode + str(i)
            name = str(feed.get("datafeedName")).casefold()
            catalog = "oficial" if "oficial" in name else "brasil" if "brasil" in name else "outro"
            metadata = {"amostra": label, "catalogo": catalog, "total": number(feed.get("totalCount")),
                        "modo_confere": feed.get("feedMode") == mode}
            for key in ("datafeedId", "referenceId"):
                if feed.get(key):
                    metadata[key + "_hash"] = hashlib.sha256(str(feed[key]).encode()).hexdigest()[:12]
            if re.fullmatch(r"[0-9T:Z. +\-]{8,32}", str(feed.get("date"))):
                metadata["date"] = feed["date"]
            out[mode][2].append(metadata)
            q = "{getItemFeedData(datafeedId:" + json.dumps(ref) + ",offset:0,limit:3){rows{columns updateType}}}"
            rows = (c.call(label, q).get("getItemFeedData") or {}).get("rows")
            if isinstance(rows, list):
                out[label] = columns(rows)


def columns(rows):
    keys, types = Counter(), Counter()
    for row in rows[:3]:
        kind = row.get("updateType")
        types[kind if kind in ("NEW", "UPDATE", "DELETE") else "ausente" if not kind else "outro"] += 1
        try:
            data = json.loads(row.get("columns"))
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict):
            keys.update(k for k in data if re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]{0,48}", k)
                        and not re.search("token|secret|credential|password|signature", k, re.I))
    return [dict(keys), dict(types)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", action="store_true", required=True)
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()
    c = None
    out = {}
    try:
        c = client(args.limit)
        rows, links = products(c, out, local())
        discovery(c, out, rows)
        feeds(c, out)
        shorten(c, out, links)
        reports(c, out)
    except Stop as error:
        out["parada"] = str(error)
    except Exception:
        out["parada"] = "formato_ou_configuracao"
    finally:
        if c:
            out.update(chamadas=c.count, autenticado=c.auth, eventos=c.events)
        print(json.dumps(out, ensure_ascii=True))
    return int("parada" in out)


if __name__ == "__main__":
    raise SystemExit(main())
