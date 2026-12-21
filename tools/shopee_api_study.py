"""Segunda rodada somente leitura. Executar explicitamente com --real."""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from itertools import combinations

from tools import shopee_api_lab as lab
from tools.global_catalog import NAMES, classify
from utils import normalize

SAMPLE = (
    (100578, "fone bluetooth"), (101061, "tênis"), (100661, "perfume"),
    (100896, "serum facial"), (101295, "halteres"), (101999, "teclado gamer"),
    (101942, "notebook"), (101998, "mouse gamer"), (100696, "controle xbox"),
    (100287, "power bank"), (100284, "carregador"), (100198, "air fryer"),
    (101218, "panela"), (100889, "secador de cabelo"),
)
MODELS = ("KF432C16BB2A/8", "JBL Quantum 910", "Electrolux EAF40")
FIELDS = "itemId shopId productName productCatIds sales priceMin priceMax ratingStar commissionRate"


def ids(rows):
    return {i for r in rows if (i := lab.identifier(r.get("itemId")))}


def ordering(pages):
    """Conta aumentos adjacentes. Não atravessar valores ausentes."""
    series = [[lab.number(r.get("sales")) for r in p] for p in pages if p]

    def measure(pairs):
        valid = [(x, y) for x, y in pairs if x is not None and y is not None]
        return [sum(x < y for x, y in valid), len(valid)]

    return [list(map(len, series)), measure((x, y) for p in series for x, y in zip(p, p[1:])),
            measure((p[-1], q[0]) for p, q in zip(series, series[1:])),
            len(set.intersection(*(ids(p) for p in pages))) if len(pages) == 2 else None]


def query(c, label, args, pages=1, limit=20, fields=FIELDS):
    result = []
    for i in range(1, pages + 1):
        q = f"{{productOfferV2({args},page:{i},limit:{limit}){{nodes{{{fields}}} pageInfo{{hasNextPage}}}}}}"
        page = c.call(f"{label}_{i}", q).get("productOfferV2") or {}
        rows = page.get("nodes") or []
        result.append(rows)
        if not rows or not (page.get("pageInfo") or {}).get("hasNextPage"):
            break
    return result


def read_local(wanted):
    catalog, matches, names = set(), defaultdict(list), {}
    counts = []
    for p in (lab.ROOT / "feeds").glob("*.csv"):
        if p.is_symlink() or p.stat().st_size not in (22249357, 198213822):
            continue
        with p.open(encoding="utf-8-sig", newline="") as f:
            count = 0
            for row in csv.DictReader(f):
                count += 1
                key = row["itemid"].strip()
                catalog.add(key)
                for i in "123":
                    if k := row.get("global_catid" + i):
                        names[k] = row.get("global_category" + i, "")
                if key in wanted:
                    matches[key].append({k: row.get(k) for k in (
                        "condition", "model_ids", "model_names", "shop_rating", "item_rating",
                        "global_item_attributes", "sale_price", "title", "shop_name")})
            counts.append(count)
    if sorted(counts) != [10000, 100000]:
        raise lab.Stop("csv_incompleto")
    return catalog, matches, names


def category(r, names):
    row = {"title": r.get("productName") or ""}
    for i, k in enumerate((r.get("productCatIds") or [])[:3], 1):
        row[f"global_category{i}"] = names.get(str(k), "")
    return classify(row, "unknown")[0]


def coverage(routes, catalog, names):
    sets = {k: ids(v) for k, v in routes.items()}
    all_ids = set.union(*sets.values())
    result = {}
    for k, group in sets.items():
        hits = ids(r for r in routes[k] if category(r, names) in NAMES[:14])
        result[k] = [len(routes[k]), len(group), len(group - catalog), len(hits),
                     len(group - set().union(*(s for label, s in sets.items() if label != k)))]
    result["pares"] = {a + "/" + b: len(sets[a] & sets[b]) for a, b in combinations(sets, 2)}
    result["total"] = [len(all_ids), len(all_ids - catalog), sorted(all_ids - catalog)[:4]]
    return result


def enrich(rows, matches):
    counts = Counter()
    seen = set()
    for r in rows:
        key = lab.identifier(r.get("itemId"))
        if key not in matches or key in seen:
            continue
        seen.add(key)
        local = matches[key]
        for k in ("condition", "model_ids", "model_names", "shop_rating", "global_item_attributes"):
            counts[k] += any((v.get(k) or "").strip() not in ("", "[]", "null") for v in local)
        for k in ("sales", "ratingStar", "commissionRate", "shopId"):
            counts[k] += lab.number(r.get(k)) is not None
        counts["titulo"] += any(normalize(v["title"]) == normalize(r["productName"]) for v in local)
        lo, hi = (lab.number(r.get(k)) for k in ("priceMin", "priceMax"))
        if lo is not None and hi is not None:
            counts["faixa"] += lo != hi
            counts["csv_na_faixa"] += any(lo <= p <= hi for v in local
                                          if (p := lab.number(v.get("sale_price"))) is not None)
    return [len(seen), counts]


def model_stats(rows, model, matches):
    pattern = (r"\bkf432c16bb2a/8\b", r"\bquantum\s*910\b", r"\beaf40\b")[MODELS.index(model)]
    hints = [r for r in rows if re.search(pattern, str(r.get("productName")), re.I)]
    return [len(ids(rows)), len(ids(hints)), len({r["shopId"] for r in hints if r.get("shopId")}),
            len(ids(hints) & matches.keys()),
            sum(any(v.get("condition") for v in matches.get(i, [])) for i in ids(hints)),
            sorted(ids(hints) - set(lab.TARGETS))[:2]]


def discovery(c, out):
    routes = {}
    for name, kind in (("recomendados", 0), ("top", 2)):
        routes[name] = sum(query(c, name, f"listType:{kind}", 2), [])
    targets = {}
    for name, param in (("cat", "productCatId"), ("kw", "keyword")):
        routes[name] = []
        for i, (cat, term) in enumerate(SAMPLE):
            value = str(cat) if name == "cat" else json.dumps(term, ensure_ascii=False)
            batch = query(c, name + str(i), param + ":" + value)[0]
            routes[name].extend(batch)
            targets[name + str(i)] = (i, batch)
    models = {m: query(c, "model" + str(i), "keyword:" + json.dumps(m))[0] for i, m in enumerate(MODELS)}
    alvos = [r for k in lab.TARGETS for r in query(c, k, "itemId:" + k)[0] if str(r["itemId"]) == k]
    rows = sum(routes.values(), [])
    catalog, matches, names = read_local(ids(rows + sum(models.values(), []) + alvos))
    out["local"] = len(catalog)
    out["rotas"] = coverage(routes, catalog, names)
    out["aderencia"] = {k: [len(batch), len(ids(r for r in batch if category(r, names) == NAMES[i]))]
                        for k, (i, batch) in targets.items()}
    out["cruzamento"] = enrich(rows, matches)
    out["modelos"] = {m: model_stats(batch, m, matches) for m, batch in models.items()}
    out["alvos"] = {str(r["itemId"]): [lab.number(r.get(k)) for k in ("priceMin", "priceMax", "sales")]
                    for r in alvos}
    out["sort"] = {}
    args = {"isolado": "", "recomendados": "listType:0", "top": "listType:2",
            "keyword": 'keyword:"fone bluetooth"', "categoria": "productCatId:100578",
            "ambos": 'productCatId:100578,keyword:"fone bluetooth"', "item": "itemId:" + lab.TARGETS[0]}
    if alvos and (seller := lab.identifier(alvos[0].get("shopId"))):
        args["loja"] = "shopId:" + seller
    for k, filters in args.items():
        pages = query(c, "sort_" + k, "sortType:2" + ("," + filters if filters else ""), 2)
        out["sort"][k] = ordering(pages)


def delta_sample(rows):
    counts, seen = Counter(), defaultdict(set)
    for row in rows:
        op = row.get("updateType")
        if op not in ("NEW", "DELETE", "UPDATE"):
            op = "outro"
        counts[op] += 1
        try:
            obj = json.loads(row.get("columns"))
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict) and (key := lab.identifier(obj.get("itemid"))):
            seen[op].add(key)
    return [counts, len(set.union(*seen.values())) if seen else 0, len(seen["NEW"] & seen["DELETE"])]


def catalogs(c, out):
    full = {}
    for mode in ("FULL", "DELTA"):
        data = c.call(mode, "{listItemFeeds(feedMode:" + mode + "){feeds{" + lab.FEED + "}}}")
        for i, f in enumerate(((data.get("listItemFeeds") or {}).get("feeds") or [])[:2]):
            name = f.get("datafeedName") or ""
            ref = f.get("datafeedId")
            date = str(f.get("date"))
            total = lab.number(f.get("totalCount"))
            label = mode + str(i)
            info = out[label] = {"nome": "oficial" if "oficial" in name.lower() else
                                 "brasil" if "brasil" in name.lower() else "outro",
                                 "data": date if re.fullmatch(r"[0-9T:Z. +\-]{8,32}", date) else None,
                                 "total": total, "modo": f.get("feedMode") == mode}
            if mode == "FULL":
                full[name] = f
                continue
            prev = full.get(name, {})
            info["iguais"] = [bool(f.get(k)) and f[k] == prev.get(k)
                              for k in ("datafeedName", "datafeedId", "referenceId", "date")]
            info["ref_full"] = bool(prev.get("datafeedId")) and prev["datafeedId"] == f.get("referenceId")
            if not total or total < 10 or not isinstance(ref, str) or not 0 < len(ref) <= 512:
                continue
            rows = []
            info["offsets"] = {}
            for offset in sorted({int((total - 10) * j / 4) for j in range(5)}):
                q = ('{getItemFeedData(datafeedId:' + json.dumps(ref)
                     + ',offset:%d,limit:10){rows{columns updateType}}}' % offset)
                data = c.call(label + "_" + str(offset), q)
                batch = (data.get("getItemFeedData") or {}).get("rows") or []
                info["offsets"][offset] = delta_sample(batch)[0]
                rows.extend(batch)
            info["amostra"] = delta_sample(rows)


def campaigns(c, out):
    schema = c.call("argumentos", "{__schema{queryType{fields{name args{name description}}}}}")
    fields = ((schema.get("__schema") or {}).get("queryType") or {}).get("fields") or []
    known = {"keyword", "sortType", "categoryId", "productCatId", "collectionId", "promotionId",
             "offerType", "listType", "matchId", "offerId", "shopId", "itemId"}
    args = {f["name"]: {a["name"]: bool(a.get("description")) for a in f["args"] if a["name"] in known}
            for f in fields if f["name"] in ("productOfferV2", "shopeeOfferV2")}
    out["args"] = args
    offers = lab.page(c, out, "recentes", "shopeeOfferV2", lab.OFFER, "sortType:1", 20, 2)
    out["colecoes"] = sum(bool(r.get("collectionId")) for r in offers)
    out["termos"] = {}
    for i, term in enumerate(("ofertas relâmpago", "flash sale", "super ofertas", "cupom", "cupons", "especial")):
        hits = sum(normalize(term) in normalize(r.get("offerName") or "") for r in offers)
        count = None
        if "keyword" in args.get("shopeeOfferV2", {}):
            batch = lab.page(c, out, "promo" + str(i), "shopeeOfferV2", lab.OFFER,
                             "keyword:" + json.dumps(term, ensure_ascii=False))
            count = len(batch)
        out["termos"][term] = [hits, count]
    cat = next((v for r in offers if (v := lab.identifier(r.get("categoryId")))), None)
    if cat:
        out["categoria_campanha"] = cat
        if "categoryId" in args.get("shopeeOfferV2", {}):
            group = lab.page(c, out, "camp_cat", "shopeeOfferV2", lab.OFFER, "categoryId:" + cat)
            out["mesma_categoria"] = sum(str(r.get("categoryId")) == cat for r in group)
        if "productCatId" in args.get("productOfferV2", {}):
            group = query(c, "cat_camp", "productCatId:" + cat)[0]
            out["itens_categoria"] = [len(group), sum(cat in map(str, r.get("productCatIds") or []) for r in group)]


def followup(c, out):
    """Projeções pequenas. Contagens separadas da amostra principal."""
    send = c.transport
    c.retries = 0

    def diagnostic(*args):
        status, obj, date = send(*args)
        if isinstance(obj, dict) and obj.get("errors"):
            lab.issue(obj["errors"])
            for err in obj["errors"]:
                code = str((err.get("extensions") or {}).get("code"))
                tags = [tag for tag in ("internal", "timeout", "busy", "parameter", "permission",
                                        "system", "invalid", "unavailable", "service", "validation")
                        if tag in str(err.get("message")).lower()]
                out.setdefault("erros", []).append([code if re.fullmatch("[0-9]{3,6}", code) else None, tags])
        return status, obj, date

    c.transport = diagnostic
    models = defaultdict(list)
    for i, term in enumerate((*MODELS, "Kingston Fury Beast RGB 8GB", "Quantum 910", "EAF40")):
        models[MODELS[i % 3]].extend(query(c, "m" + str(i), "keyword:" + json.dumps(term),
                                          limit=10, fields="itemId shopId productName priceMin priceMax")[0])
    _, matches, _ = read_local(ids(sum(models.values(), [])))
    out["modelos"] = {m: model_stats(batch, m, matches) for m, batch in models.items()}
    minimal = "itemId shopId sales"
    anchor = query(c, "anchor", "itemId:" + lab.TARGETS[0], fields=minimal)[0]
    filters = {"kw": 'keyword:"fone bluetooth"', "cat": "productCatId:100578"}
    if anchor and (sid := lab.identifier(anchor[0].get("shopId"))):
        filters["loja"] = "shopId:" + sid
    for label, arg in filters.items():
        out[label] = ordering(query(c, label, "sortType:2," + arg, 2, 10, minimal))
    for i in (1, 3, 5, 7, 13):
        batch = query(c, "extra" + str(i), "keyword:" + json.dumps(SAMPLE[i][1], ensure_ascii=False),
                      limit=10, fields=minimal)[0]
        out[str(i)] = len(ids(batch))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", action="store_true", required=True)
    parser.add_argument("--limit", type=int, default=85)
    parser.add_argument("--follow-up", action="store_true")
    args = parser.parse_args()
    c, out = None, {}
    try:
        c = lab.client(args.limit)
        for phase in ((followup,) if args.follow_up else (catalogs, campaigns, discovery)):
            phase(c, out)
            print(phase.__name__, c.count, flush=True)
    except lab.Stop as exc:
        out["parada"] = str(exc)
    except Exception as exc:
        out["parada"] = type(exc).__name__
    finally:
        if c:
            out["tentativas"] = c.count
            out["estados"] = Counter(c.events.values())
            out["falhas"] = {k: v for k, v in c.events.items() if v != "ok"}
        print(json.dumps(out, ensure_ascii=True))
    return int("parada" in out)


if __name__ == "__main__":
    raise SystemExit(main())
