"""Busca limitada por evidência estruturada. O título só pode vetar uma fusão."""
import json
import re

from utils import normalize

ESSENTIAL = {
    "phones": ("capacity", "color", "ram"),
    "hardware": ("capacity", "interface"),
    "appliances": ("voltage", "color"),
    "small_appliances": ("voltage", "power"),
    "fashion": ("size", "color"),
}
GUARDS = re.compile(
    r"\b(?:pro|max|plus|ultra|mini|lite|se|kit|combo|usado|recondicionado|refurbished|"
    r"compat[ií]vel|capa|case|adaptador|pelicula|carregador|acessorio|bivolt|"
    r"\d+(?:[.,]\d+)?\s*(?:gb|tb|mb|v|unidades|un|pecas|ml|kg|cm)|"
    r"(?:tam|tamanho)\s*\w+)\b")


def guards(title):
    return sorted({re.sub(r"\s", "", word) for word in GUARDS.findall(normalize(title))})


def evidence(profile):
    if profile.get("invalid_code"):
        return None, "codigo_invalido"
    if profile.get("gtin"):
        return ("gtin", profile["gtin"]), "alta"
    if profile.get("brand") and profile.get("mpn"):
        return ("mpn", profile["brand"], profile["mpn"]), "alta"
    required = ESSENTIAL.get(profile["category"])
    if required and all(profile.get(k) for k in (*required, "brand", "model", "condition", "pack", "kind")):
        return ("modelo", profile["brand"], profile["model"], profile["category"]), "moderada"
    return None, "insuficiente"


def index_product(conn, canonical, profile):
    token, _ = evidence(profile)
    if token:
        conn.execute("INSERT INTO match_keys VALUES (?,?)", (json.dumps(token), canonical))


def schema(conn, version):
    conn.execute("""CREATE TABLE IF NOT EXISTS match_keys (
        token TEXT, canonical_id TEXT REFERENCES canonical_products(id),
        PRIMARY KEY(token,canonical_id))""")
    if version == 6:
        for canonical, encoded in conn.execute("SELECT id,profile FROM canonical_products"):
            index_product(conn, canonical, json.loads(encoded))


def choose(conn, profile):
    token, confidence = evidence(profile)
    if not token:
        return None, dict(reason=confidence, confidence="nenhuma")
    rows = conn.execute("""SELECT c.id,c.profile FROM match_keys k
        JOIN canonical_products c ON c.id=k.canonical_id WHERE k.token=? LIMIT 33""",
                        (json.dumps(token),)).fetchall()
    decision = dict(evidence=token[0], confidence="nenhuma")
    if len(rows) > 32:
        return None, dict(decision, reason="muitos_candidatos")
    matches = []
    conflicts = set()
    for canonical, encoded in rows:
        other = json.loads(encoded)
        diff = {key for key in profile.keys() | other.keys() if profile.get(key) != other.get(key)}
        if diff:
            conflicts.update(diff)
        else:
            matches.append(canonical)
    if len(matches) == 1:
        return matches[0], dict(decision, confidence=confidence, reason="compativel")
    reason = "ambiguidade" if matches else "conflito" if conflicts else "sem_candidato"
    return None, dict(decision, reason=reason, fields=sorted(conflicts))
