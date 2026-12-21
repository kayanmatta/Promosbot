"""Coleta e curadoria independente. Nenhum canal de publicação."""
import argparse
import csv
import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from itertools import chain

from config import Settings, load_dotenv
from shopee_curation import candidate_record, diverse, evaluate, merge, policy, prioritize, public_link
from shopee_provenance import load_registry
from tools import shopee_api_lab as lab
from tools.global_offline import SIZES
from tools.shopee_api_study import SAMPLE, query
from utils import normalize


def key_for(row):
    values = [row.get(k, "").strip() for k in ("itemid", "title", "model_ids", "model_names", "condition")]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def discover(c, stats):
    products, blocked = {}, set()
    for i, args in enumerate(chain(("listType:0", "listType:2"),
                                   (arg for cat, term in SAMPLE for arg in (
                                       "productCatId:" + str(cat), "keyword:" + json.dumps(term, ensure_ascii=False))))):
        if c.count >= c.limit // 2:
            break
        for item in query(c, "route" + str(i), args, fields=lab.PRODUCT)[0]:
            key = lab.identifier(item.get("itemId"))
            if not key:
                continue
            prior = products.setdefault(key, item)
            if any(item.get(k) != prior.get(k) for k in ("shopId", "productName", "priceMin", "priceMax")):
                blocked.add(key)
    stats.update(api_descoberta=len(products), conflitos_api=len(blocked))
    return products, blocked


def classify_all(rows, names, items, blocked, cfg, now, observations, stats, *, registry=None):
    results = {}
    for key in sorted((rows.keys() | items.keys()) - blocked):
        item = items.get(key)
        try:
            row = merge(rows.get(key), item, names) if item else rows[key]
            result = evaluate(row, cfg, now, observations.get(key_for(row), {}), item, registry=registry)
            if item and key in rows:
                result["origem"] = "API+CSV"
        except (ValueError, TypeError, ArithmeticError, KeyError):
            stats["inconsistentes"] = stats.get("inconsistentes", 0) + 1
            blocked.add(key)
            continue
        results[key] = result
    return results


def refresh(c, results, rows, names, cfg, observations, stats, previous, *, registry=None, watch_limit=50):
    eligible = [r for r in results.values() if r["decisao"] == "elegiveis"]
    watching = prioritize(results, watch_limit, previous)
    queue = [r["id"] for r in diverse(eligible, 50) + watching]
    checked = set()
    for key in queue:
        candidate = results.get(key)
        if key in checked or c.count >= c.limit:
            continue
        checked.add(key)
        previous[key] = datetime.now(timezone.utc).isoformat()
        try:
            batch = query(c, "check" + key, "itemId:" + key, limit=1, fields=lab.PRODUCT)[0]
            if len(batch) != 1 or lab.identifier(batch[0].get("itemId")) != key:
                raise ValueError
            item = batch[0]
            row = merge(rows.get(key), item, names)
            if candidate and (normalize(candidate["nome"]) != normalize(row["title"])
                              or candidate["link"] != public_link(row["product_link"])):
                raise ValueError("identidade_divergente")
            now = datetime.now(timezone.utc)
            token = key_for(row)
            result = evaluate(row, cfg, now, observations.get(token, {}), item, registry=registry)
            if key in rows:
                result["origem"] = "API+CSV"
            results[key] = result
            if result["decisao"] != "rejeitados" and result["preco_vinculado"]:
                observations.setdefault(token, {})[now.isoformat()] = result["preco"]
            stats["revalidados"] = stats.get("revalidados", 0) + 1
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            if candidate and exc.args == ("identidade_divergente",):
                candidate.update(decisao="rejeitados", publicacao="bloqueada", publicavel=False,
                                 procedencia="contraditoria", fundamento_procedencia="identidade_divergente",
                                 candidato=False, prioritario=False, vetos="procedencia_contraditoria",
                                 motivos="identidade_divergente")
            elif candidate:
                candidate.update(decisao="revisao", publicacao="revisao", publicavel=False, candidato=False, prioritario=False,
                                 motivos="revalidacao_inconclusiva " + candidate["motivos"])
    for r in eligible:
        if r["id"] not in checked:
            r.update(decisao="revisao", publicacao="revisao", publicavel=False, candidato=False, motivos="aguarda_revalidacao")
    prioritize(results, watch_limit, previous)
    stats["consultas_id"] = len(checked)


def cell(value):
    if not isinstance(value, str):
        return value
    text = " ".join(value.split())
    if re.search(r"(?i)bearer |token=|password=|signature=|credential=|@|://", text):
        return "(oculto)"
    return ("'" if text.startswith(("=", "+", "-", "@")) else "") + text[:512]


def export(folder, results, stats, observations, previous, *, watch_limit=50):
    folder.mkdir(mode=0o700)
    selected_watch = prioritize(results, watch_limit, previous)
    stats["procedencia"] = Counter(r["procedencia"] for r in results.values())
    stats["decisoes"] = Counter(r["decisao"] for r in results.values())
    stats["motivos"] = Counter(reason for r in results.values() if r["decisao"] == "rejeitados"
                               for reason in r["vetos"].split()).most_common(20)
    stats["distribuicao"] = {label: Counter(r["categoria"] for r in results.values() if r["decisao"] == label)
                             for label in stats["decisoes"]}
    stats["listas"] = {}
    for label, cap in (("elegiveis", 50), ("monitorar", watch_limit), ("rejeitados", 30)):
        pool = [r for r in results.values() if r["decisao"] == label]
        selected = diverse(pool, cap)
        stats["listas"][label] = Counter(r["categoria"] for r in selected)
        with (folder / (label + ".csv")).open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(next(iter(results.values()))), delimiter=";")
            writer.writeheader()
            for r in selected:
                writer.writerow({k: v if k in ("link", "imagem") else cell(v) for k, v in r.items()})
    watch = {r["id"]: previous.get(r["id"], "") for r in selected_watch}
    with (folder / "candidatos.jsonl").open("x", encoding="utf-8") as f:
        # A projeção privada não é uma autorização de envio.
        for r in results.values():
            if r["candidato"]:
                record = candidate_record(r)
                record["nome"] = cell(record["nome"])
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
    with (folder / "resumo.json").open("x", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    with (folder / "monitoramento.json").open("x", encoding="utf-8") as f:
        json.dump(dict(ids=watch, historico=observations), f, allow_nan=False)


def previous_run(root):
    paths = sorted(root.glob("curadoria_*/monitoramento.json"), reverse=True)
    for path in paths:
        if path.parent.is_symlink() or path.is_symlink() or path.stat().st_size > 8 << 20:
            continue
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        history = {}
        for key, samples in state["historico"].items():
            retained = {t: p for t, p in samples.items()
                        if 0 <= (datetime.now(timezone.utc) - datetime.fromisoformat(t)).days < 30}
            if retained:
                history[key] = retained
        return {k: v for k, v in state["ids"].items() if lab.identifier(k)}, history
    return {}, {}


def review_sample(sample, prior):
    """Reaplica vetos às amostras exportadas. Nunca promove um anúncio."""
    def read(folder, label):
        with (folder / (label + ".csv")).open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=";")
            return list(reader), reader.fieldnames

    earlier = {r["id"]: r for r in read(prior, "monitorar")[0] if r["origem"] == "API+CSV"}
    report = {}
    dest = sample / "listas"
    dest.mkdir()
    for label in ("monitorar", "rejeitados", "elegiveis"):
        data, fields = read(sample, label)
        kept = []
        for r in data:
            if label != "rejeitados" and policy(r["marketplace"], r["categoria"], r["nome"]):
                continue
            old = earlier.get(r["id"])
            r["vendas_rodada_anterior"] = ""
            if old and all(r[k] and r[k] == old[k] for k in ("nome", "link", "vendedor")):
                r["vendas_rodada_anterior"] = old["vendas"]
            kept.append(r)
        fields = fields + ["vendas_rodada_anterior"]
        with (dest / (label + ".csv")).open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, delimiter=";")
            writer.writeheader()
            writer.writerows(kept)
        report[label] = dict(total=len(kept), categorias=Counter(r["categoria"] for r in kept),
                             vendas=sum(bool(r["vendas"] or r["vendas_rodada_anterior"]) for r in kept),
                             vendedores=sum(bool(r["vendedor"]) for r in kept),
                             motivos=Counter(v for r in kept for v in r["vetos"].split()))
    with (dest / "distribuicao.json").open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return report


def catalogs(root, filenames):
    paths = {}
    for i, (name, size) in enumerate(SIZES.items()):
        if filenames:
            filename = filenames[i]
            if not re.fullmatch(r"[\w .()-]+\.csv", filename, re.I):
                raise lab.Stop("nome_csv_invalido")
            matches = [root / filename]
        else:
            matches = [p for p in root.glob("*.csv") if not p.is_symlink() and p.stat().st_size == size]
        if len(matches) != 1 or matches[0].is_symlink() or not matches[0].is_file():
            raise lab.Stop("catalogos_locais")
        paths[name] = matches[0]
    if len(set(paths.values())) != 2:
        raise lab.Stop("catalogos_repetidos")
    return paths


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--simulate", action="store_true")
    mode.add_argument("--collect", action="store_true")
    parser.add_argument("--real", required=True, action="store_true")
    parser.add_argument("--limit", type=int, default=80)
    parser.add_argument("--watch-limit", type=int, default=50)
    args = parser.parse_args()
    if not 0 <= args.watch_limit <= 10000:
        parser.error("--watch-limit deve estar entre 0 e 10000")
    root = lab.ROOT / "feeds"
    stats = {}
    c = None
    try:
        if root.is_symlink() or root.resolve().parent != lab.ROOT.resolve():
            raise lab.Stop("diretorio_invalido")
        root.mkdir(exist_ok=True)
        registry = load_registry(root / "procedencia")
        if args.collect:
            env = dict(os.environ)
            load_dotenv(lab.ROOT / ".env", env, read_only=True)
            if env.get("SHOPEE_API_ENABLED", "").lower() != "true":
                raise lab.Stop("integracao_desabilitada")
            root = root / "operacional"
            if root.is_symlink():
                raise lab.Stop("diretorio_invalido")
            root.mkdir(exist_ok=True)
        cfg = Settings(admission_mode="active", require_affiliate=True)
        previous, observations = previous_run(root)
        rows, names = {}, {}
        c = lab.client(args.limit)
        items, blocked = discover(c, stats)
        print("API", len(items), c.count, flush=True)
        if not items:
            raise lab.Stop("api_sem_produtos")
        results = classify_all(rows, names, items, blocked, cfg, datetime.now(timezone.utc), observations, stats,
                               registry=registry)
        if not results:
            raise lab.Stop("api_sem_registros_validos")
        for key in blocked:
            previous.pop(key, None)
        refresh(c, results, rows, names, cfg, observations, stats, previous,
                registry=registry, watch_limit=args.watch_limit)
        folder = root / datetime.now().strftime("curadoria_%Y%m%d_%H%M%S")
        stats.update(pasta=folder.name, tentativas=c.count, eventos=Counter(c.events.values()))
        export(folder, results, stats, observations, previous, watch_limit=args.watch_limit)
        print(json.dumps({k: v for k, v in stats.items() if k != "distribuicao"}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(str(exc) if isinstance(exc, lab.Stop) else type(exc).__name__, "tentativas", c.count if c else 0)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
