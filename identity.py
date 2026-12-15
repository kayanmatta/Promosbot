"""Identidade local. Nenhuma chave deste módulo substitui a de publicação."""
import hashlib
import json
import re
from dataclasses import dataclass
from uuid import uuid4

from utils import normalize
import matching

FIELDS = ("gtin", "ean", "brand", "model", "mpn", "capacity", "color", "size",
          "voltage", "pack", "condition", "kind", "ram", "interface", "power", "material")


def gtin(value):
    if not isinstance(value, str):
        return None
    digits = value.strip()
    if len(digits) not in (8, 12, 13, 14) or not re.fullmatch("[0-9]+", digits) or not int(digits):
        return None
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(reversed(digits)))
    return None if total % 10 else digits.zfill(14)


def attributes(data):
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in FIELDS if k in data and type(data[k]) in (str, int)
            and 0 < len(str(data[k]).strip()) <= 160}


def normalized(product):
    return {"category": product.category_key, **normalize_fields(product.identity)}


def normalize_fields(data):
    result = {}
    raw = attributes(data)
    for key, value in raw.items():
        if key in ("ean", "gtin"):
            code = gtin(value)
            if not code or result.get("gtin", code) != code:
                result["invalid_code"] = True
            if code:
                result["gtin"] = code
            continue
        text = " ".join(normalize(str(value)).split())
        if key in ("capacity", "ram", "voltage", "power"):
            text = re.sub(r"(?<=\d) +(?=[a-z])", "", text)
        result[key] = text
    return result


@dataclass(frozen=True)
class Listing:
    id: int
    canonical_id: str


def schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS canonical_products (
        id TEXT PRIMARY KEY, profile TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS listings (
        id INTEGER PRIMARY KEY, source TEXT NOT NULL, external_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL, canonical_id TEXT NOT NULL REFERENCES canonical_products(id),
        original TEXT NOT NULL, title TEXT NOT NULL, decision TEXT NOT NULL,
        UNIQUE(source, external_id, fingerprint))""")
    conn.execute("CREATE INDEX IF NOT EXISTS listing_product ON listings(canonical_id)")


def key(product):
    profile = normalized(product)
    markers = matching.guards(product.title)
    if markers:
        profile["title_guards"] = markers
    encoded = json.dumps(profile, sort_keys=True)
    fingerprint = hashlib.sha256(encoded.encode()).hexdigest()
    return (product.source, product.external_id or product.url, fingerprint), encoded


def resolve(conn, product):
    lookup, encoded = key(product)
    row = conn.execute("""SELECT id, canonical_id FROM listings
        WHERE source=? AND external_id=? AND fingerprint=?""", lookup).fetchone()
    if row:
        return Listing(*row)
    profile = json.loads(encoded)
    canonical, decision = matching.choose(conn, profile)
    if canonical is None:
        canonical = uuid4().hex
        conn.execute("INSERT INTO canonical_products VALUES (?,?)", (canonical, encoded))
        matching.index_product(conn, canonical, profile)
    original = json.dumps(dict(attributes=attributes(product.identity),
                               category=product.category, category_id=product.source_category_id))
    cursor = conn.execute("""INSERT INTO listings
        (source,external_id,fingerprint,canonical_id,original,title,decision)
        VALUES (?,?,?,?,?,?,?)""", (*lookup, canonical, original, product.title, json.dumps(decision)))
    return Listing(cursor.lastrowid, canonical)
