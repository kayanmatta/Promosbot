"""Amostra e diagnóstico local do Global. Não abre o ambiente nem a fila operacional."""
import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from collectors import _brl, _shopee_product, _shopee_rejection
from config import Settings
from coverage_stream import checked_path
from product_quality import evaluate
from shopee_cache import identity
from shopee_discovery import Routes
from shopee_profile import PRIVATE
from tools.global_catalog import GROUPS, OUT, PRIORITY, classify
from tools.global_offline import COLUMNS, SIZES
from utils import normalize, parse_brl

ROOT = Path(__file__).resolve().parents[1] / "feeds"
SIM = "global_20261215_162811.csv"
HUMAN = ("categoria_correta", "desejabilidade", "identidade", "autenticidade",
         "qualidade", "oportunidade", "decisao", "justificativa")
EXTRA = ("categoria_original subcategoria vendedor preco_original_BRL historico curtidas vendas "
         "variantes evidencia motivo_categoria descoberta regra_promocoes regra_achadinhos").split()
FIELDS = ["numero", "seed", "estrato", *("qualidade_documental" if c == "qualidade" else c for c in COLUMNS),
          *EXTRA, *HUMAN]
SUSPECT = re.compile(r"\b(?:fone|headset|headphone|tenis|perfume|skincare|academia|gamer|notebook|"
                     r"mouse|controle|gamepad|smartphone|air ?fryer|tablet|monitor|ssd|ram|smartwatch|"
                     r"projetor|teclado|microfone|webcam|console|carregador|relogio|power ?bank)\b")
ALERTS = {"preco_sem_opcao", "opcoes_invalidas", "tensoes_multiplas", "capacidades_multiplas",
          "ambiguidade_documental", "conflito_documental", "condicao_incerta", "sem_nota", "usado"}


def clean(value, limit=220):
    value = " ".join(str(value or "").split())
    if (PRIVATE.search(re.sub(r"(?<=\d)\.(?=\d)", ",", value)) or
            re.search(r"(?i)bearer|credential|auth|chave privada|\d(?:[,. -]*\d){6}|[a-z0-9_-]{24,}", value)):
        return "(oculto)"
    return value[:limit].lstrip("=+-@ \t")


def local_rows(path, delimiter=","):
    path, size = checked_path(path)
    if size > 256 << 20 or path.suffix.lower() != ".csv":
        raise ValueError("Arquivo fora dos limites")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for n, row in enumerate(csv.DictReader(stream, delimiter=delimiter, strict=True), 1):
            if n > 150000 or None in row or None in row.values():
                raise ValueError("CSV inválido")
            yield row


def pool(path, rng):
    # Dois reservatórios evitam reter quase 100 mil descartes.
    kept, bins, seen = {}, defaultdict(list), Counter()
    for row in local_rows(path, ";"):
        if list(row) != COLUMNS or not re.fullmatch("s[a-f0-9]{20}", row["ref"]):
            raise ValueError("Simulação incompatível")
        if row["categoria"] != OUT:
            if PRIORITY.get(row["categoria"]) != row["prioridade"]:
                raise ValueError("Prioridade incompatível")
            kept[row["ref"]] = row
            continue
        hint = bool(SUSPECT.search(normalize(row["titulo"] + " " + row["n3"])))
        bucket = bins[hint]
        seen[hint] += 1
        if len(bucket) < 1500:
            bucket.append(row)
        else:
            j = rng.randrange(seen[hint])
            if j < len(bucket):
                bucket[j] = row
    for hint, bucket in bins.items():
        for row in bucket:
            row["_hint"] = hint
            kept[row["ref"]] = row
    return kept


def fetch_fields(kept, paths):
    # Apenas a projeção necessária para aplicar Routes e conferir a pontuação documental.
    keys = ("title price sale_price item_rating product_link product_short_link image_link itemid "
            "global_category1 global_category2 global_category3 global_catid1 global_catid2 "
            "shop_name like model_names description global_item_attributes condition").split()
    for path in paths:
        for row in local_rows(path):
            ref = "s" + identity(row)[1].hex()[:20]
            if ref in kept:
                fields = kept[ref].setdefault("_data", {})
                for k in keys:
                    if row.get(k, "").strip():
                        if k in fields and fields[k].strip() != row[k].strip():
                            raise ValueError("Catálogos divergentes da simulação")
                        fields[k] = row[k]
    if any("_data" not in item for item in kept.values()):
        raise ValueError("Referência sem correspondência")


def route(row, routes, cfg):
    common = _shopee_rejection(row, [], cfg.shopee_min_rating)
    for counts in routes.funnel.values():
        counts.clear()
    accepted, _ = routes.classify(row, common if _brl(row) else "moeda", cfg.search_queries)
    reasons = [next(iter(routes.funnel[k].keys() - {"lidas"})) for k in ("promocoes", "achadinhos")]
    return "+".join(accepted) or "excluido", *reasons


def diagnose(kept):
    cfg = Settings()
    routes = Routes(cfg, "hibrido")
    stats, dimensions = Counter(), Counter()
    for entry in kept.values():
        data = entry["_data"]
        entry["descoberta"], entry["regra_promocoes"], entry["regra_achadinhos"] = route(data, routes, cfg)
        if entry["categoria"] != OUT:
            p = _shopee_product(data, [], 0)
            if not p or f"{p.price:.2f}" != entry["preco_BRL"]:
                raise ValueError("Preço incompatível com a referência")
            q = evaluate(p, cfg)
            if q.score != float(entry["qualidade"]):
                raise ValueError("Qualidade incompatível com a simulação")
            dimensions.update(q.dimensions)
            stats[entry["prioridade"], entry["categoria"], entry["descoberta"],
                  entry["regra_promocoes"], entry["regra_achadinhos"]] += 1
        for field in ("description", "global_item_attributes", "product_link", "product_short_link", "image_link"):
            data.pop(field, None)
    return stats, {k: round(v / sum(stats.values()), 4) for k, v in dimensions.items()}


def stratum(row):
    if row["categoria"] == OUT:
        return "fora_pista" if row["_hint"] else "fora_controle"
    if (row["etapa"] == "REVISAO" and row["condicao"] == "novo_declarado"
            and row["risco_variante"] == "0" and "conflito_documental" not in row["motivos"]):
        return row["prioridade"]
    return "alerta"


def features(row):
    d = row["_data"]
    cat = row["categoria"] if row["categoria"] != OUT else d.get("global_category1", "")
    fam = row["familia"] if row["familia"] != "unknown" else row["n3"] or d.get("global_category2", "")
    seller = normalize(d.get("shop_name", "").strip())
    band = sum(float(row["preco_BRL"] or 0) >= n for n in (50, 100, 250, 500, 1000))
    alerts = tuple(sorted(set(row["motivos"].split()) & ALERTS)) if stratum(row) == "alerta" else ()
    return cat, fam, seller, band, alerts


def choose(kept, rng):
    groups = defaultdict(list)
    for ref, row in sorted(kept.items()):
        if row["categoria"] == OUT and row["n3"] == "Shooting Survival Games":
            continue
        if clean(row["_data"]["title"], 512) == "(oculto)" and row["titulo"] == "(oculto)":
            continue
        groups[stratum(row)].append((*features(row), rng.random(), ref))
    sellers = Counter()
    blocks = [[] for _ in range(10)]
    for group, count in [*((g, 30) for g in GROUPS), ("alerta", 40), ("fora_pista", 20), ("fora_controle", 20)]:
        choices = groups[group]
        chosen = []
        if len(choices) < count:
            raise ValueError("Estrato insuficiente: " + group)
        cats, fams, bands, risks = Counter(), Counter(), Counter(), Counter()

        def score(record):
            cat, fam, seller, band, flags, tie, ref = record
            repeat = sellers[seller] if seller else 0
            return (min((risks[f] for f in flags), default=0), cats[cat] > 0,
                    repeat, cats[cat]*3 + fams[fam] + bands[band], tie, ref)

        for _ in range(count):
            record = min(choices, key=score)
            choices.remove(record)
            cat, fam, seller, band, flags, _, ref = record
            cats[cat] += 1
            fams[fam] += 1
            bands[band] += 1
            risks.update(flags)
            if seller:
                sellers[seller] += 1
            chosen.append(kept[ref])
        rng.shuffle(chosen)
        for i, row in enumerate(chosen):
            blocks[i % 10].append(row)
    for block in blocks:
        rng.shuffle(block)
    return [item for block in blocks for item in block]


def export(row, number, seed):
    d = row["_data"]
    item = {k: clean(row[k]) for k in COLUMNS}
    item["ref"] = row["ref"]
    # Códigos de diagnóstico locais. Não ocultar nomes longos como se fossem tokens.
    if re.fullmatch(r"[a-z_ ]*", row["motivos"]):
        item["motivos"] = row["motivos"]
    item["qualidade_documental"] = item.pop("qualidade")
    price = parse_brl(d.get("price"))
    original = f"{price:.2f}" if price and price > float(row["preco_BRL"]) else ""
    title = clean(d["title"], 512)
    if title == "(oculto)":
        title = clean(row["titulo"])
    variants = clean(d.get("model_names"), 320)
    context = [row[k] for k in ("familia", "papel", "n3") if row[k] not in ("", "unknown")]
    reason = ("pista textual ou N3 fora do catálogo" if row.get("_hint") else "sem enquadramento no Global"
              ) if row["categoria"] == OUT else "regra Global " + row["categoria"]
    if row["categoria"] != OUT:
        without_title = classify(dict(d, title=""), row["papel"])[0]
        without_leaf = classify(dict(d, global_category3=""), row["papel"])[0]
        if without_title == row["categoria"]:
            reason += " por taxonomia da fonte"
        elif without_leaf != row["categoria"]:
            reason += " por título e terceiro nível"
        else:
            reason += " por título e contexto"
    item.update(numero=number, seed=seed, estrato=stratum(row), titulo=title,
                categoria_original=clean(d.get("global_category1")), subcategoria=clean(d.get("global_category2")),
                vendedor=clean(d.get("shop_name")), preco_original_BRL=original, historico="indisponível",
                curtidas=d["like"] if d.get("like", "").isdecimal() else "", vendas="", variantes=variants,
                evidencia=clean(" / ".join(context)), motivo_categoria=reason,
                descoberta=row["descoberta"], regra_promocoes=row["regra_promocoes"],
                regra_achadinhos=row["regra_achadinhos"])
    return item


def generate(seed):
    rng = random.Random(seed)
    kept = pool(ROOT / SIM, rng)
    paths = []
    for size in SIZES.values():
        found = [p for p in ROOT.glob("*.csv") if not p.is_symlink() and p.is_file() and p.stat().st_size == size]
        if len(found) != 1:
            raise ValueError("Catálogos ausentes ou ambíguos")
        paths.extend(found)
    fetch_fields(kept, paths)
    stats, dimensions = diagnose(kept)
    if sum(stats.values()) != 9781 or sum(n for k, n in stats.items() if k[2] != "excluido") != 361:
        raise ValueError("O funil divergiu da simulação de referência")
    batch = choose(kept, rng)
    sample = ROOT / f"avaliacao_{seed}.csv"
    report = ROOT / f"descoberta_{seed}.csv"
    if report.exists() or sample.exists():
        raise ValueError("Saída já existe. Preserve as avaliações e escolha outra seed.")
    with sample.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, delimiter=";")
        writer.writeheader()
        writer.writerows(export(row, i, seed) for i, row in enumerate(batch, 1))
    with report.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["prioridade", "categoria", "descoberta", "promocoes", "achadinhos", "quantidade"])
        writer.writerows([*k, n] for k, n in sorted(stats.items()))
    print("Dimensões médias", dimensions)
    print(sample.name, report.name)


def assessment(path):
    from itertools import islice
    records = list(islice(local_rows(path, ";"), 201))
    if len(records) != 200 or any(list(r) != FIELDS for r in records):
        raise ValueError("Esperadas 200 avaliações com o cabeçalho original")
    if len({r["ref"] for r in records}) != 200 or any(not re.fullmatch("s[a-f0-9]{20}", r["ref"]) for r in records):
        raise ValueError("Referências duplicadas ou inválidas")
    return records


def archive(path, reviewer):
    records = assessment(path)
    marked = [r for r in records if any(r[k].strip() for k in HUMAN)]
    if not marked:
        raise ValueError("Nenhuma avaliação preenchida")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dest = ROOT / f"revisao_{reviewer}_{stamp}.jsonl"
    with dest.open("x", encoding="utf8") as out:
        for r in marked:
            doc = dict(version=1, reviewer=reviewer, utc=stamp, ref=r["ref"], seed=r["seed"],
                       snapshot=SIM, observed={k:r[k] for k in ("categoria","estrato","prioridade","condicao","descoberta")},
                       human={k:r[k].strip() or None for k in HUMAN}, verified=False)
            out.write(json.dumps(doc, ensure_ascii=False) + "\n")
    print(dest.name, len(marked))


def block_rows(records, block):
    if not 1 <= block <= 10:
        raise ValueError("Bloco fora do intervalo 1 a 10")
    return records[(block-1)*20:block*20]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=1011)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate", action="store_true")
    mode.add_argument("--block", type=int, choices=range(1, 11))
    mode.add_argument("--archive", choices=("A", "B"))
    args = parser.parse_args()
    path = ROOT / f"avaliacao_{args.seed}.csv"
    if args.generate:
        generate(args.seed)
    elif args.archive:
        archive(path, args.archive)
    else:
        for r in block_rows(assessment(path), args.block):
            print(clean(r["numero"]), r["ref"], clean(r["titulo"], 120),
                  "R$", clean(r["preco_BRL"]), clean(r["categoria"]), clean(r["estrato"]))


if __name__ == "__main__":
    main()
