"""Cobertura exclusivamente local. Nenhum canal, credencial ou histórico persistente."""
import csv
import gzip
import hashlib
import json
import math
import sys
import time
import zlib
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from itertools import combinations

import admission
import finds
import identity
import matching
import product_quality
import ranking
from affiliate import AffiliateLinkBuilder
from collectors import _norm_key, _shopee_product, excluded_word
from config import Settings
from coverage_stream import Budget, Limit, LocalLimits, Scan, safe_name
from content_readiness import assess_content, image_reference
from price_analysis import summarize
from pricing import calculate
from revalidation import review
from shopee_profile import count, label, preview_title
from utils import redact

BANDS = ("até 50", "50 a 200", "200 a 1000", "1000 ou mais")
THEMES = (
    finds.Theme("Organização", ("organizador", "caixa organizadora", "porta temperos")),
    finds.Theme("Iluminação e decoração", ("luminária", "abajur", "fita led", "cortina")),
    finds.Theme("Cozinha", ("escorredor", "frigideira", "panela", "caneca personalizada")),
    finds.Theme("Setup", ("hub usb", "mouse pad", "suporte de celular")),
    finds.Theme("Pets", ("comedouro", "arranhador", "cama pet")),
    finds.Theme("Ferramentas", ("furadeira", "parafusadeira")),
)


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


def inspect_file(path, scan, cfg, themes, now, history, progress):
    stats = defaultdict(Counter)
    ids = {}
    samples = {}
    missing = 0
    problem = None
    try:
        with scan.text(path) as stream:
            reader = csv.reader(scan.lines(stream), strict=True)
            fields = [_norm_key(k) for k in next(reader, [])]
            if (len(fields) > 128 or len(set(fields)) != len(fields)
                    or not {"title", "price", "product_link"} <= set(fields)):
                raise csv.Error("header")
            for values in reader:
                if not values:
                    continue
                scan.record()
                if scan.total % 5000 == 0:
                    progress()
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
                    scan.reserve()
                except Limit:
                    scan.total -= 1
                    raise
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
            scan.check()
    except Limit as exc:
        if not scan.total or exc.detail["código"] == "razao_gzip":
            raise
        problem = exc.detail
    if not scan.total:
        raise csv.Error("empty")
    total = scan.total
    coverage = stats["evidências"]
    accumulated = coverage.pop("soma_cobertura", 0)
    coverage["cobertura_média_pct"] = (round(accumulated / coverage["analisados"], 2)
                                        if coverage["analisados"] else None)
    conflicts = sum(sig is None for sig, _ in ids.values())
    summary = dict(registros=total, únicos=len(ids), sem_identificador=missing,
                   duplicados=total-missing-len(ids), conflitos=conflicts,
                   decisões=Counter(status for _, status in ids.values()), distribuição=dict(stats))
    summary["estado"] = "parcial" if problem else "completa"
    if problem:
        summary.update(erro=problem["código"], detalhe=problem)
    return summary, ids, samples


def analyze(paths, examples=8, *, themes=THEMES, budget=None, limits=None, progress=None):
    if not 1 <= len(paths) <= 8 or not 0 <= examples <= 40 or not 1 <= len(themes) <= 12:
        raise ValueError
    limits = limits or LocalLimits()
    budget = budget or Budget.for_run(limits)
    cfg = Settings(admission_mode="active")
    now = datetime.now(timezone.utc)
    history = summarize([], now, 30, 5, None, "BRL")
    files, sets, unique, samples = {}, {}, {}, {}
    for index, path in enumerate(paths, 1):
        alias = f"F{index}"
        scan = Scan(limits, budget)
        filename = safe_name(path, alias)

        def notify():
            if progress:
                progress(f"{alias} {filename} • {scan.total} registros • {scan.raw} bytes lidos")

        notify()
        summary = {"estado": "malsucedida"}
        try:
            summary, ids, groups = inspect_file(path, scan, cfg, themes, now, history, notify)
        except Limit as exc:
            summary.update(erro=exc.detail["código"], detalhe=exc.detail)
        except MemoryError:
            summary["erro"] = "memoria_insuficiente"
        except UnicodeDecodeError:
            summary["erro"] = "codificacao_utf8"
        except csv.Error:
            summary["erro"] = "parsing_csv"
        except (gzip.BadGzipFile, EOFError, zlib.error):
            summary["erro"] = "gzip_invalido"
        except (OSError, ValueError, OverflowError):
            summary["erro"] = "arquivo_inacessivel_ou_invalido"
        summary.update(nome=filename, tamanho_bytes=scan.size, bytes_lidos=scan.raw,
                       bytes_expandidos=scan.expanded, registros_lidos=scan.total,
                       segundos=round(time.monotonic()-scan.start, 3))
        files[alias] = summary
        if progress:
            progress(f"{alias} {filename} • {summary['estado']} • {scan.total} registros "
                     f"• {summary.get('erro', 'OK')}")
        if summary["estado"] == "malsucedida":
            continue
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
    state = ("malsucedida" if not sets else "parcial" if any("erro" in f for f in files.values())
             else "completa")
    return dict(estado=state, arquivos=files, interseções=overlap, únicos=len(unique),
                registros=sum(report.get("registros", 0) for report in files.values()),
                fontes_independentes=int(bool(unique)),
                repetidos_entre_arquivos=sum(map(len, sets.values()))-len(unique),
                conflitos=sum(sig is None for sig, _ in unique.values()),
                decisões=Counter(status for _, status in unique.values()), amostras=selected,
                escopo="Shopee local. Sem histórico, verificação de estoque, imagens ou preço atual. Sem publicação.")


def run(paths, examples, limits=None):
    def progress(message):
        if hasattr(sys.stderr, "buffer"):
            sys.stderr.buffer.write((message + "\n").encode("utf-8"))
            sys.stderr.buffer.flush()
        else:
            print(message, file=sys.stderr, flush=True)

    result = analyze(paths, examples, limits=limits, progress=progress)
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(payload.encode("utf-8"))
    else:
        sys.stdout.write(payload)
    return int(result["estado"] != "completa")
