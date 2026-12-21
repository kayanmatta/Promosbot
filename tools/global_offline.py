"""Simulação local do Global. Sem ambiente privado, rede, canais ou persistência operacional."""
import csv
import json
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
from heapq import nsmallest
from itertools import islice
from pathlib import Path
from types import SimpleNamespace

import identity
import matching
import product_quality
import ranking
from collection_budget import Budget, Policy
from collectors import _brl, _shopee_product, _shopee_rejection
from config import Settings
from coverage_stream import checked_path
from price_analysis import summarize
from pricing import calculate
from shopee_cache import rows, identity as listing
from shopee_evidence import parse_attributes
from shopee_merge import Comparison
from shopee_multi import MultiFeed, consolidate
from shopee_profile import preview_title
from tools.global_catalog import classify, OUT, PRIORITY

SIZES = {"br": 22249357, "oficial": 198213822}
COLUMNS = ("ref origem titulo preco_BRL categoria prioridade n3 familia papel condicao marca_declarada "
           "compatibilidade modelo_declarado pista_modelo opcoes desalinhadas risco_variante tensao capacidade "
           "material tamanho nota_produto nota_loja qualidade cobertura confianca etapa motivos").split()


def safe(text):
    if not text:
        return ""
    if re.search(r"(?i)://|www|[=@?#\\]|bearer|credential|api.?key|auth|key=|[a-z0-9_-]{24,}", text):
        return "(oculto)"
    return preview_title(text, 100)


def rating(raw):
    try:
        value = float(raw)
        if math.isfinite(value) and 0 < value <= 5:
            return value
    except (TypeError, ValueError):
        pass
    return ""


def evidence(row):
    collected = []
    parse_attributes(row.get("global_item_attributes", "").strip(), collected.append)
    attrs = defaultdict(set)
    if collected and isinstance(collected[0], list):
        for entry in collected[0]:
            if not isinstance(entry, dict) or type(entry.get("attr_id")) is not int:
                continue
            text = entry.get("formatted_value")
            if isinstance(text, str) and text.strip() and len(text) <= 160:
                attrs[entry["attr_id"]].add(text.strip().casefold())
    explicit = row.get("condition", "").strip().casefold()
    hint = attrs[100413]
    new = {"new", "novo", "nova"}
    used = {"used", "second hand", "usado", "usada", "refurbished", "recondicionado"}
    if explicit in used:
        state = "usado"
    elif explicit == "new":
        state = "conflito" if hint & used else "novo_declarado"
    elif not explicit and hint and hint <= new:
        state = "novo_inferido"
    elif hint & used:
        state = "possivel_usado"
    else:
        state = "desconhecida"
    ids = row.get("model_ids", "").split("|") if row.get("model_ids") else []
    names = row.get("model_names", "").split("|") if row.get("model_names") else []
    mismatch = len(ids) != len(names)
    invalid = (mismatch or any(not n.strip() for n in names) or len(set(ids)) != len(ids)
               or any(not i.isdecimal() for i in ids))
    hints = " ".join([row["title"][:512], *names[:256]])
    volts = {v.upper() for v in attrs[100323] if re.fullmatch(r"[1-9]\d{0,2}v", v)}
    volts.update(v + "V" for v in re.findall(r"\b(110|127|220|230|240)\s*v\b", hints, re.I))
    capacity = {v.upper() for v in attrs[100465] if re.fullmatch(r"[1-9]\d{0,3}[gt]b", v)}
    capacity.update(v.replace(" ", "").upper() for v in re.findall(r"\b[1-9]\d{0,3} *(?:gb|tb)\b", hints, re.I))
    risks = []
    if len(ids) > 1:
        risks.append("preco_sem_opcao")
    if invalid:
        risks.append("opcoes_invalidas")
    if len(volts) > 1:
        risks.append("tensoes_multiplas")
    if len(capacity) > 1:
        risks.append("capacidades_multiplas")
    return dict(condicao=state, opcoes=len(ids) or "", desalinhadas=int(mismatch),
                compatibilidade=safe(" ".join(sorted((attrs[100488] | attrs[100490]) - {"others"}))),
                pista_modelo=safe(" ".join(sorted(attrs[101040]))),
                tensao=" ".join(sorted(volts)[:6]), capacidade=" ".join(sorted(capacity)[:6]),
                material=safe(" ".join(sorted(attrs[100134] - {"others"})[:4])),
                tamanho=safe(" ".join(sorted(attrs[100942] | attrs[101029])[:3]))), risks


def evaluate(row, cfg, now, history):
    info, risk = evidence(row)
    p = _shopee_product(row, [], 0)
    valid = bool(p and p.is_valid() and math.isfinite(p.price) and math.isfinite(p.original_price or 0))
    info.update(titulo=safe(row["title"]), nota_loja=rating(row.get("shop_rating")),
                nota_produto=rating(row.get("item_rating")), n3=safe(row.get("global_category3")))
    rank = None
    role = "unknown"
    if p:
        p.fetched_at = now
        q = product_quality.evaluate(p, cfg)
        family, role = q.context[-2:]
        if valid:
            level = matching.evidence(identity.normalized(p))[1]
            trust = ranking.confidence(p, history, calculate(p, now), "unknown", level, cfg, now, local_file=True)
            info.update(preco_BRL=f"{p.price:.2f}", confianca=trust.total)
        profile = p.enrichment["normalized"]
        info.update(qualidade=q.score, cobertura=q.coverage, familia=family,
                    marca_declarada=safe(profile.get("brand")), modelo_declarado=safe(profile.get("model")))
        if not info["pista_modelo"]:
            kind, codes = product_quality.identification(p)
            if kind == "modelo inferido":
                info["pista_modelo"] = safe(" ".join(codes))
        if "price_variant" in q.conflicts:
            risk.append("ambiguidade_documental")
        rank = (not valid or bool(q.conflicts), -q.score, -q.relevance, p.dedupe_key)
    category, role = classify(row, role)
    priority = PRIORITY.get(category, "fora")
    info.update(categoria=category, prioridade=priority, papel=role, risco_variante=int(bool(risk)))
    reasons = []
    if not valid or not _brl(row):
        reasons.append("integridade")
    if info["condicao"] == "usado":
        reasons.append("usado")
    if reasons:
        stage = "REJEITADO"
    elif category == OUT:
        stage = "FORA"
        reasons.append("sem_enquadramento")
    else:
        stage = "REVISAO"
        if info["condicao"] != "novo_declarado":
            reasons.append("condicao_incerta")
        if priority == "otimo_preco":
            reasons.append("sem_historico_comparavel")
        if not info["nota_produto"]:
            reasons.append("sem_nota")
        if q.conflicts:
            reasons.append("conflito_documental")
        reasons.extend(("autenticidade_pendente", "qualidade_nao_comprovada", "atualidade_pendente"))
    info.update(etapa=stage, motivos=" ".join(reasons + risk))
    return info, rank


def files_indexed(paths, stack, budget):
    files = {}
    for alias, path in paths.items():
        path, size = checked_path(path)
        if size > 256 << 20 or path.suffix.lower() != ".csv":
            raise ValueError
        stream = stack.enter_context(path.open("rb"))
        index = {}
        n = 0
        for n, row in enumerate(rows(stream, budget), 1):
            if n > 150000 or stream.tell() > 256 << 20:
                raise ValueError
            raw, key = listing(row)
            if not raw:
                raise ValueError
            signature = sha256(repr(sorted((k, v.strip()) for k, v in row.items() if v.strip())).encode()).digest()
            if index.setdefault(key, signature) != signature:
                index[key] = None
        files[alias] = SimpleNamespace(index=index, file=stream, count=n)
    return files


def peak_mib():
    if os.name == "nt":
        import ctypes as ct
        class Memory(ct.Structure):
            _fields_ = [("cb", ct.c_ulong), ("faults", ct.c_ulong), ("peak", ct.c_size_t),
                        ("other", ct.c_size_t * 7)]
        mem = Memory()
        proc = ct.windll.kernel32.GetCurrentProcess
        proc.restype = ct.c_void_p
        if ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(proc()), ct.byref(mem), ct.sizeof(mem)):
            return round(mem.peak / 1048576, 1)
    else:
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1048576 if sys.platform == "darwin" else 1024), 1)


def simulate(paths, output, block=250):
    if set(paths) != set(SIZES) or not 1 <= block <= 1000:
        raise ValueError
    start = time.monotonic()
    cfg = Settings()
    now = datetime.now(timezone.utc)
    history = summarize([], now, 30, 5, None, "BRL")
    counters = defaultdict(Counter)
    feed = MultiFeed(cfg, "hibrido")
    feed.budget = Budget(Policy(seconds=600))
    feed.comparison = Comparison()
    feed.signatures, feed.rejections, feed.last_stats = {}, {}, Counter()
    feed.partial = False
    feed.cache.report = {a: {"seconds": 0} for a in paths}
    with ExitStack() as stack:
        files = files_indexed(paths, stack, feed.budget)
        owners, shared, differences = consolidate(files, feed.budget)
        stream = feed.resolved(files, owners, differences)
        writer = csv.DictWriter(output, fieldnames=COLUMNS, delimiter=";")
        writer.writeheader()

        def candidates():
            while batch := list(islice(stream, block)):
                for key, _, row in batch:
                    info, rank = evaluate(row, cfg, now, history)
                    info.update(ref="s" + key.hex()[:20], origem="+".join(shared.get(key, [owners[key]])))
                    writer.writerow(info)
                    for field in ("categoria", "prioridade", "etapa", "papel", "condicao", "confianca"):
                        counters[field][info.get(field, "ausente")] += 1
                    for field in ("n3", "marca_declarada", "modelo_declarado", "pista_modelo", "compatibilidade",
                                  "material", "tamanho", "tensao", "capacidade", "nota_produto", "nota_loja",
                                  "desalinhadas", "risco_variante"):
                        if info.get(field):
                            counters["cobertura"][field] += 1
                    if info["categoria"] != OUT:
                        funnel = counters["funil"]
                        funnel["catalogo"] += 1
                        if info["etapa"] == "REVISAO":
                            counters["revisao"].update(info["motivos"].split())
                            funnel["integro_sem_usado_declarado"] += 1
                            if info["condicao"] == "novo_declarado":
                                funnel["novo_declarado"] += 1
                                if not info["risco_variante"]:
                                    funnel["sem_alerta_variante"] += 1
                                    if "conflito_documental" not in info["motivos"]:
                                        funnel["sem_conflito_documental"] += 1
                                        counters["triagem"][info["prioridade"]] += 1
                    if info["etapa"] == "REJEITADO":
                        counters["rejeicao"].update(info["motivos"].split())
                    common = _shopee_rejection(row, [], cfg.shopee_min_rating)
                    routes, _ = feed.routes.classify(row, common, cfg.search_queries)
                    if rank and routes and _brl(row):
                        counters["rotas_padrao"][info["prioridade"]] += 1
                        yield rank, info["prioridade"]
                feed.budget.check()

        # Só a comparação retém o top 500. O CSV e os totais já incluem toda a entrada.
        for _, priority in nsmallest(cfg.collection.products, candidates()):
            counters["corte_padrao"][priority] += 1
        if feed.fields_limited:
            raise ValueError
        for key in sorted(feed.comparison.blocked):
            writer.writerow(dict(ref="s" + key.hex()[:20], etapa="REJEITADO", motivos="conflito_fontes"))
            counters["etapa"]["REJEITADO"] += 1
            counters["rejeicao"]["conflito_fontes"] += 1
        total = sum(s.count for s in files.values())
        if sum(counters["etapa"].values()) != len(owners):
            raise ValueError
        return dict(linhas=total, unicos=len(owners), compartilhados=len(shared),
                    conflitos=len(feed.comparison.blocked), segundos=round(time.monotonic()-start, 2),
                    pico_MiB=peak_mib(), **counters)


def main():
    root = Path(__file__).resolve().parents[1] / "feeds"
    paths = {}
    for name, size in SIZES.items():
        found = [p for p in root.glob("*.csv") if not p.is_symlink() and p.is_file() and p.stat().st_size == size]
        if len(found) != 1:
            raise ValueError
        paths[name] = found[0]
    name = datetime.now().strftime("global_%Y%m%d_%H%M%S.csv")
    for path in paths.values():
        checked_path(path)
    with (root / name).open("x", encoding="utf-8-sig", newline="") as output:
        result = simulate(paths, output)
    print(json.dumps(dict(arquivo=name, **result), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, csv.Error, KeyError):
        sys.exit("Simulação interrompida. Confira arquivos, limites e formato. Desconsidere CSV parcial.")
