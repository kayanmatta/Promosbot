"""Cobertura exclusivamente local. Nenhum canal, credencial ou histórico persistente."""
import csv
import gzip
import hashlib
import io
import json
import math
import os
import stat
import time
import zlib
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import admission
import finds
import identity
import matching
import product_quality
import ranking
from affiliate import AffiliateLinkBuilder
from collectors import _norm_key, _shopee_product, excluded_word
from config import Settings
from content_readiness import assess_content, image_reference
from price_analysis import summarize
from pricing import calculate
from revalidation import review
from shopee_profile import count, label, preview_title
from utils import redact

MB = 1 << 20
BANDS = ("até 50", "50 a 200", "200 a 1000", "1000 ou mais")
THEMES = (
    finds.Theme("Organização", ("organizador", "caixa organizadora", "porta temperos")),
    finds.Theme("Iluminação e decoração", ("luminária", "abajur", "fita led", "cortina")),
    finds.Theme("Cozinha", ("escorredor", "frigideira", "panela", "caneca personalizada")),
    finds.Theme("Setup", ("hub usb", "mouse pad", "suporte de celular")),
    finds.Theme("Pets", ("comedouro", "arranhador", "cama pet")),
    finds.Theme("Ferramentas", ("furadeira", "parafusadeira")),
)


class Limit(ValueError):
    pass


@dataclass
class Budget:
    raw: int = 128 * MB
    expanded: int = 192 * MB
    rows: int = 100000
    deadline: float = field(default_factory=lambda: time.monotonic() + 300)

    def check(self, end):
        if time.monotonic() >= min(end, self.deadline):
            raise Limit


def local_data(name, budget, end):
    name = os.fspath(name)
    if (name.startswith(("//", "\\\\")) or ":" in os.path.splitdrive(name)[1]
            or not name.lower().endswith((".csv", ".csv.gz"))):
        raise ValueError
    path = Path(name).absolute()
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError
    if not stat.S_ISREG(info.st_mode) or info.st_size > min(64 * MB, budget.raw):
        raise Limit
    with path.open("rb") as stream:
        raw = stream.read(info.st_size + 1)
    budget.raw -= len(raw)
    if len(raw) != info.st_size:
        raise ValueError
    data = io.BytesIO()
    source = io.BytesIO(raw)
    if raw.startswith(b"\x1f\x8b"):
        source = gzip.GzipFile(fileobj=source)
    with source:
        while True:
            budget.check(end)
            part = source.read(min(65536, max(0, budget.expanded) + 1))
            if not part:
                break
            budget.expanded -= len(part)
            if budget.expanded < 0 or data.tell() + len(part) > 96 * MB:
                raise Limit
            data.write(part)
    data.seek(0)
    return data


def fingerprint(text):
    return hashlib.sha256(text.encode()).digest()


def grade(p, settings, now, history, match, content):
    """Simulação documental sem crédito por recência, histórico ou consulta independente."""
    try:
        link = AffiliateLinkBuilder().build(p)
        check = review(p, settings, link, now)
    except (ValueError, ArithmeticError):
        return "REJECTED", ("produto_ou_link",)
    if not check.allowed or p.discount_pct > settings.max_discount_pct:
        return "REJECTED", (check.reason if not check.allowed else "desconto_excessivo",)
    if not match and p.discount_pct < settings.min_discount_pct:
        return "REJECTED", ("sem_tema_ou_desconto",)
    if settings.shopee_min_rating and (p.rating is None or not settings.shopee_min_rating <= p.rating <= 5):
        return "REJECTED", ("filtro_de_nota",)
    if excluded_word(p.title, settings.exclude_words):
        return "REJECTED", ("exclusão_global",)
    cost = calculate(p, now)
    level = matching.evidence(identity.normalized(p))[1]
    trust = ranking.confidence(p, history, cost, "unknown", level, settings, now, local_file=True)
    score = (finds.score_find(p, match, settings, now, content=content.score, local_file=True)
             if match else ranking.score(p, history, cost, "unknown", settings, now, local_file=True))
    decision = admission.decide(p, score, trust, history, settings, match=match)
    if decision.status == "APPROVED":
        return "REVIEW", ("atualidade_não_verificada",)
    return decision.status, decision.reasons


def measure(row, cfg, themes, now, history, stats):
    p = _shopee_product(row, [], 0)
    if p is None or not math.isfinite(p.price) or not math.isfinite(p.original_price or 0):
        raise ValueError
    p.fetched_at = now
    data = p.enrichment
    facts = data["explicit"]
    q = product_quality.evaluate(p, cfg)
    family = q.context[-2]
    band = BANDS[bisect_right((50, 200, 1000), p.price)]
    match = next((m for theme in themes if (m := finds.identify(p, theme, cfg, now))), None)
    theme = match.theme.name if match else "sem tema"
    content = assess_content(p)
    status, reasons = grade(p, cfg, now, history, match, content)
    image = {None: "ausente", True: "referência válida", False: "referência inválida"}[image_reference(p.image_url)]
    safe_title = preview_title(redact(p.title))
    kind, codes = product_quality.identification(replace(p, title=safe_title))
    brand = preview_title(str(facts["brand"]["value"])) if "brand" in facts else None
    model = preview_title(str(facts["model"]["value"])) if "model" in facts else None
    for name, value in (("famílias", family), ("temas", theme), ("preços_BRL", band),
                        ("imagens", image), ("descrições", data["description_status"]),
                        ("atributos", data["attributes_format"]), ("marcas", brand or "ausente"),
                        ("modelos", kind), ("qualidade_aparente", q.apparent)):
        count(stats[name], value)
    for level in (1, 2):
        code = q.context[2 if level == 1 else 4] or ""
        name = label(row.get(f"global_category{level}", ""))
        count(stats[f"categoria_{level}"], f"{code if code.isdigit() and len(code)<=12 else '?'} {name}")
    stats["ambiguidades"].update(data["ambiguous"])
    stats["motivos"].update(reasons)
    coverage = stats["evidências"]
    coverage["analisados"] += 1
    coverage["soma_cobertura"] += q.coverage
    for key in ("brand", "model", "mpn", "gtin", "ean", "sold_count"):
        coverage[key] += int(key in facts)
    coverage["itemid"] += int(bool(row.get("itemid")))
    coverage["nota_média"] += int(p.rating is not None and 0 <= p.rating <= 5)
    volume = ranking.rating_volume(p)
    coverage["com_volume"] += int(bool(volume))
    if volume:
        count(stats["volume_avaliações"], str(volume) if volume < 10 else "10 a 99" if volume < 100 else "100+")
    rep = row.get("seller_reputation_pct", "")
    if rep:
        try:
            valid = 0 <= float(rep) <= 100
        except ValueError:
            valid = False
        stats["reputação_pct"]["declarada" if valid else "inválida"] += 1
        if valid:
            count(stats["valores_reputação_pct"], str(float(rep)))
    else:
        stats["reputação_pct"]["ausente"] += 1
    sample = dict(título=safe_title, preço_BRL=p.price, família=family,
                  tema=theme, faixa=band, marca=brand, modelo=model, identificação=kind,
                  códigos=codes, evidências=q.positive, ausentes=q.unknown, conflitos=q.conflicts,
                  imagem=image, documental=q.score, cobertura=q.coverage, relevância=q.relevance,
                  avaliações=product_quality.reviews(p), aparente=q.apparent,
                  comprovada=q.proven, decisão=status, motivos=reasons)
    return status, sample


def bounded_lines(stream, budget, end):
    while True:
        budget.check(end)
        line = stream.readline(262145)
        if not line:
            break
        if len(line) > 262144 or line.count(",") > 4096:
            raise Limit
        yield line


def inspect_file(path, budget, cfg, themes, now, history):
    end = time.monotonic() + 90
    data = local_data(path, budget, end)
    stats = defaultdict(Counter)
    ids = {}
    samples = {}
    total = missing = 0
    with io.TextIOWrapper(data, encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(bounded_lines(stream, budget, end), strict=True)
        fields = [_norm_key(k) for k in next(reader, [])]
        if (len(fields) > 128 or len(set(fields)) != len(fields)
                or not {"title", "price", "product_link"} <= set(fields)):
            raise ValueError
        for values in reader:
            budget.check(end)
            if not values:
                continue
            total += 1
            budget.rows -= 1
            if total > 50000 or budget.rows < 0:
                raise Limit
            row = dict(zip(fields, (v.strip() for v in values)))
            external = row.get("itemid") or row.get("product_link")
            if not external:
                missing += 1
                continue
            key = fingerprint(external)
            signature = fingerprint(json.dumps(row, sort_keys=True))
            if key in ids:
                if ids[key][0] != signature:
                    ids[key] = (None, "REJECTED")
                continue
            try:
                if len(values) != len(fields):
                    raise ValueError
                status, sample = measure(row, cfg, themes, now, history, stats)
            except (ValueError, TypeError, ArithmeticError, LookupError):
                stats["motivos"]["dados_inválidos"] += 1
                status = "REJECTED"
            else:
                group = sample["família"], sample["tema"], sample["faixa"]
                if group not in samples or key < samples[group][0]:
                    samples[group] = key, sample
            ids[key] = (signature, status)
    budget.check(end)
    if not total:
        raise ValueError
    coverage = stats["evidências"]
    accumulated = coverage.pop("soma_cobertura", 0)
    coverage["cobertura_média_pct"] = (round(accumulated / coverage["analisados"], 2)
                                        if coverage["analisados"] else None)
    conflicts = sum(sig is None for sig, _ in ids.values())
    summary = dict(registros=total, únicos=len(ids), sem_identificador=missing,
                   duplicados=total-missing-len(ids), conflitos=conflicts,
                   decisões=Counter(status for _, status in ids.values()), distribuição=dict(stats))
    return summary, ids, samples


def analyze(paths, examples=8, *, themes=THEMES, budget=None):
    if not 1 <= len(paths) <= 8 or not 0 <= examples <= 40 or not 1 <= len(themes) <= 12:
        raise ValueError
    budget = budget or Budget()
    cfg = Settings(admission_mode="active")
    now = datetime.now(timezone.utc)
    history = summarize([], now, 30, 5, None, "BRL")
    files, sets, unique, samples = {}, {}, {}, {}
    for index, path in enumerate(paths, 1):
        alias = f"F{index}"
        try:
            summary, ids, groups = inspect_file(path, budget, cfg, themes, now, history)
        except Limit:
            files[alias] = {"erro": "limite de tamanho, tempo ou registros"}
            continue
        except (OSError, ValueError, csv.Error, EOFError, zlib.error, OverflowError):
            files[alias] = {"erro": "arquivo local inacessível ou CSV inválido"}
            continue
        files[alias] = summary
        sets[alias] = set(ids)
        for key, entry in ids.items():
            if key in unique and unique[key] != entry:
                unique[key] = None, "REJECTED"
            else:
                unique[key] = entry
        for group, pair in groups.items():
            if group not in samples or pair[0] < samples[group][0]:
                samples[group] = pair
    overlap = {f"{a}/{b}": len(sets[a] & sets[b]) for a, b in combinations(sets, 2)}
    selected = []
    represented = set()
    pool = {group: pair for group, pair in samples.items() if unique[pair[0]][0] is not None}
    while pool and len(selected) < examples:
        def priority(group):
            return -sum(token not in represented for token in enumerate(group)), pool[group][0]
        group = min(pool, key=priority)
        represented.update(enumerate(group))
        key, sample = pool.pop(group)
        selected.append(dict(sample, arquivos=[alias for alias in sets if key in sets[alias]]))
    return dict(arquivos=files, interseções=overlap, únicos=len(unique),
                registros=sum(report.get("registros", 0) for report in files.values()),
                fontes_independentes=int(bool(unique)),
                repetidos_entre_arquivos=sum(map(len, sets.values()))-len(unique),
                conflitos=sum(sig is None for sig, _ in unique.values()),
                decisões=Counter(status for _, status in unique.values()), amostras=selected,
                escopo="Shopee local. Sem histórico, verificação de estoque, imagens ou preço atual. Sem publicação.")


def run(paths, examples):
    result = analyze(paths, examples)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(any("erro" in report for report in result["arquivos"].values()))
