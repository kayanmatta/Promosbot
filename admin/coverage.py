"""Contagens por anúncio distinto na consulta. Não inclui termos ou URLs."""
from collections import Counter, defaultdict

from tools.global_catalog import PRIORITY


def blockers(row):
    veto = set(row.get("vetos", "").split())
    gaps = set()
    if row["condicao"] not in ("novo_declarado", "usado", "recondicionado", "conflito"):
        gaps.add("condição não comprovada")
    if row["procedencia"] == "insuficiente":
        gaps.add("procedência pendente")
    if not row["preco_vinculado"]:
        gaps.add("variante sem vínculo")
    if not row["historico_suficiente"] or not row["preco_vinculado"]:
        gaps.add("sem referência comparável")
    if not row["link_rastreavel"]:
        gaps.add("sem link de afiliado válido")
    if "documentacao_insuficiente" in row["motivos"].split():
        gaps.add("documentação insuficiente")
    return veto, gaps


def diagnose(ids, evaluated, retained, conflicts):
    counts = Counter(coletados=len(ids), identificados=len(evaluated), relevantes=0, incompletos=0,
                     rejeitados=0, qualidade=0, obsolescencia=0, qualificadas=0)
    reasons, combinations = Counter(), Counter()
    categories = defaultdict(Counter)
    for key in ids:
        row = evaluated.get(key)
        if not row:
            reasons["conflito" if key in conflicts else "integridade ou filtro da consulta"] += 1
            continue
        veto, gaps = blockers(row)
        group = categories[row["categoria"] if row["categoria"] in PRIORITY else "Outras"]
        group["identificados"] += 1
        if key not in retained:
            gaps.add("fora do recorte da consulta")
        elif not veto and row["categoria"] in PRIORITY:
            counts["relevantes"] += 1
            group["relevantes"] += 1
            if row.get("qualificada"):
                counts["qualificadas"] += 1
        if gaps - {"fora do recorte da consulta"}:
            counts["incompletos"] += 1
        if veto:
            counts["rejeitados"] += 1
            if "nota_abaixo_piso" in veto:
                counts["qualidade"] += 1
            if veto & {"tecnologia_ultrapassada", "geracao_memoria_legada"}:
                counts["obsolescencia"] += 1
        flags = gaps | veto
        reasons.update(flags)
        if len(flags) > 1:
            combinations[" + ".join(sorted(flags))] += 1
    return dict(counts=counts, reasons=reasons, combinations=combinations, categories=dict(categories))
