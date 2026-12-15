"""Evidências do anúncio. Não promovem atributos à identidade nem associam preço a uma opção."""
import json
import re
from collections import defaultdict

import identity
from shopee_description import description_text
from utils import normalize


ATTRIBUTE = "global_item_attributes"
COUNTS = ("sold_count", "rating_count")
LABELS = {key: key for key in (*identity.FIELDS, *COUNTS)}
LABELS.update({
    "marca": "brand", "modelo": "model", "capacidade": "capacity", "cor": "color",
    "tamanho": "size", "voltagem": "voltage", "tensao": "voltage", "potencia": "power",
    "unidades_por_embalagem": "pack", "unidades_vendidas": "sold_count",
    "quantidade_de_avaliacoes": "rating_count",
})
CATEGORY_IDS = {
    "category_id": ("global_category1_id", "global_catid1"),
    "subcategory_id": ("global_category2_id", "global_catid2"),
}
UNITS = {
    "capacity": r"tb|gb|mb",
    "voltage": r"volts?|v",
    "pack": r"unidades?|un|pcs|pecas?|units?",
}
MEASURES = {
    key: re.compile(rf"(?<![\w.,])(\d{{1,6}}(?:[.,]\d{{1,3}})?)\s*"
                    rf"(?:(?:a|ate|to|/|-|ou|e)\s*(\d{{1,6}})\s*)?({units})\b")
    for key, units in UNITS.items()
}
OPTIONS = re.compile(r"\b(?:escolha (?:a |o )?(?:opcao|modelo|variacao)|a partir de|"
                     r"variacoes|preco varia|select variant|starting at)\b")


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def parse_attributes(text, observe=None):
    """Reconhece representações genéricas. Nunca interpreta texto livre como código."""
    if not text:
        return "ausente", []
    if len(text) > 16384:
        return "excessivo", []
    if not text.startswith(("{", "[")):
        return "texto", []
    try:
        obj = json.loads(text, object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        return "json_invalido", []
    if len(obj) > 64:
        return "excessivo", []
    if observe is not None:
        observe(obj)
    if isinstance(obj, dict):
        shape = "objeto_aninhado" if any(isinstance(v, (dict, list)) for v in obj.values()) else "objeto"
        return shape, list(obj.items())
    if obj and all(isinstance(entry, dict) and isinstance(entry.get("name"), str)
                   and "value" in entry for entry in obj):
        return "lista_nome_valor", [(entry["name"], entry["value"]) for entry in obj]
    if obj and all(isinstance(entry, dict) for entry in obj):
        return "lista_de_objetos", []
    return "lista_sem_mapeamento", []


def field_name(key):
    return LABELS.get(normalize(key.strip()).replace(" ", "_")) if len(key) <= 80 else None


def scalar(field, value):
    if type(value) not in (str, int):
        return None
    text = str(value).strip()
    if not text or len(text) > 160 or not text.isprintable() or "://" in text:
        return None
    if normalize(text) in {"n/a", "null", "none", "desconhecido", "nao informado", "-"}:
        return None
    if field in COUNTS:
        return int(text) if re.fullmatch("[0-9]{1,12}", text) else None
    if field in ("ean", "gtin") and not identity.gtin(value):
        return None
    if field in CATEGORY_IDS and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", text):
        return None
    return text


def measures(text):
    text = normalize(text)
    for field, pattern in MEASURES.items():
        for first, second, unit in pattern.findall(text):
            suffix = {"voltage": "v", "pack": "un"}.get(field, unit)
            for number in (first, second):
                if number:
                    yield field, number.replace(",", ".") + suffix


def enrich(row, observe=None):
    facts = defaultdict(dict)
    ambiguous = set()
    inferred = defaultdict(dict)

    def add(field, raw, origin):
        if isinstance(raw, list):
            if len(raw) > 1:
                ambiguous.add(field)
            if len(raw) > 8:
                return
        for part in raw if isinstance(raw, list) else [raw]:
            value = scalar(field, part)
            if value is None:
                continue
            normalized = identity.normalize_fields({field: value}).get(field, value)
            if field in UNITS:
                options = set(measures(str(value)))
                if len(options) > 1:
                    ambiguous.add(field)
                elif len(options) == 1:
                    normalized = next(iter(options))[1]
            facts[field].setdefault(normalized, {"value": value, "origin": origin})

    for field, aliases in CATEGORY_IDS.items():
        for alias in aliases:
            add(field, row.get(alias), alias)
    add("subcategory", row.get("global_category2"), "global_category2")
    for key in row:
        field = field_name(key)
        if field:
            add(field, row[key], key)
    shape, entries = parse_attributes((row.get(ATTRIBUTE) or "").strip(), observe)
    for key, raw in entries:
        field = field_name(key)
        if field:
            add(field, raw, ATTRIBUTE + "." + key.strip())

    description, status = description_text((row.get("description") or "").strip())
    for origin, text in (("title", (row.get("title") or "")[:1024]), ("description", description)):
        if OPTIONS.search(normalize(text)):
            ambiguous.add("price_variant")
        for field, value in measures(text):
            if len(inferred[field]) < 8:
                inferred[field].setdefault(value, origin)

    for key in facts.keys() | inferred.keys():
        if len(facts[key].keys() | inferred[key].keys()) > 1:
            ambiguous.add(key)
    explicit = {k: next(iter(values.values())) for k, values in facts.items() if values and k not in ambiguous}
    profile = identity.normalize_fields({k: v["value"] for k, v in explicit.items()})
    if profile.get("invalid_code"):
        ambiguous.update(("gtin", "ean"))
        profile.pop("gtin", None)
        for key in ("gtin", "ean"):
            explicit.pop(key, None)
    if ambiguous.intersection({"capacity", "pack", "voltage", "size", "color", "model"}):
        ambiguous.add("price_variant")
    return {
        "description": description or None, "description_status": status, "attributes_format": shape,
        "explicit": explicit, "normalized": profile,
        "inferred": {k: v for k, v in inferred.items() if v},
        "conflicts": {k: list(v.values()) for k, v in facts.items() if k in ambiguous and v},
        "ambiguous": sorted(ambiguous),
    }
