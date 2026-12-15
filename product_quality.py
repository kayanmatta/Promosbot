"""Qualidade documental local. Nenhuma inferência de autenticidade ou economia."""
from dataclasses import dataclass
import re
import unicodedata

import identity
import matching
from content_readiness import Metadata, assess_content
from ranking import rating_volume, weights
from shopee_evidence import enrich


SIMPLE = {"organizer", "shelf", "curtain", "rug", "cookware", "pet_bed", "scratcher"}
SPEC = {
    **{family: ("material", "size") for family in SIMPLE},
    "ssd": ("capacity", "interface"),
    "smartwatch": ("size", "interface"),
    "earphones": ("interface",), "headphones": ("interface",), "headset": ("interface",),
    "drill": ("power", "voltage"), "blender": ("power", "voltage"),
    "fridge": ("capacity", "voltage"), "air_fryer": ("capacity", "voltage"),
}


CODE = re.compile(r"(?<![\w-])(?:[a-z]{1,5}-?\d{1,5}[a-z]{0,2})(?![\w-])", re.I)
MODEL = re.compile(r"\b(?:modelo|model)\s*[:#-]?\s*$", re.I)


def identification(p):
    """C\u00f3digos textuais s\u00e3o apenas pistas para a revis\u00e3o, sem pontos ou v\u00ednculo."""
    data = p.enrichment
    confirmed = identity.normalized(p).get("model") or data.get("normalized", {}).get("model")
    if confirmed and "model" not in data.get("ambiguous", ()):
        return "modelo expl\u00edcito da fonte", ()
    codes = []
    inferred = False
    title = unicodedata.normalize("NFKC", p.title[:1024])
    title = re.sub(r"(?<=[A-Za-z])\s*[-\u2010\u2011\u2012\u2013\u2014\u2212]\s*(?=\d)", "-", title)
    for hit in CODE.finditer(title):
        code = hit.group().upper()
        if code not in codes:
            codes.append(code)
        inferred |= bool(MODEL.search(title[:hit.start()]))
    if len(codes) == 1 and inferred:
        return "modelo inferido", tuple(codes)
    codes.sort(key=lambda code: "-" not in code)
    return ("identificador textual" if codes else "modelo desconhecido"), tuple(codes[:3])


def reviews(p):
    if p.rating is None:
        return "sem nota"
    count = rating_volume(p)
    if count:
        return f"nota {p.rating:g} com {count} avalia\u00e7\u00f5es"
    return f"nota {p.rating:g} sem volume confirmado"


@dataclass(frozen=True)
class Quality:
    score: float
    coverage: float
    relevance: int
    dimensions: dict
    positive: tuple
    negative: tuple
    unknown: tuple
    conflicts: tuple
    context: tuple
    apparent: str
    proven: bool | None = None


def evaluate(p, settings):
    family = p.commercial_family
    data = p.enrichment or enrich({"title": p.title})
    facts = data.get("explicit", {})
    inferred = data.get("inferred", {})
    conflicts = set(data.get("ambiguous", ()))
    if p.enrichment:
        conflicts.update(enrich({"title": p.title})["ambiguous"])
    profile = identity.normalized(p)
    for key, value in data.get("normalized", {}).items():
        if key in profile and profile[key] != value:
            conflicts.add(key)
        else:
            profile[key] = value
    for key, choices in inferred.items():
        if key in profile and key in ("capacity", "voltage") and profile[key] not in choices:
            conflicts.add(key)
    if conflicts.intersection({"capacity", "voltage", "pack", "color", "size", "model"}):
        conflicts.add("price_variant")
    if profile.get("invalid_code"):
        conflicts.add("gtin")
    for key in conflicts:
        profile.pop(key, None)

    content = assess_content(p, Metadata(p.source, data.get("description")))
    required = SPEC.get(family.family, matching.ESSENTIAL.get(p.category_key, ("material", "size")))
    sub = facts.get("subcategory", {}).get("value")
    context = (p.category_key, p.category, p.source_category_id, sub,
               facts.get("subcategory_id", {}).get("value"), family.family, family.role)
    signals = {"title": content.title, "description": content.description or None,
               "image": content.url_valid, "brand": bool(profile.get("brand")) or None,
               "model": bool(profile.get("model") or profile.get("mpn")) or None,
               "family": family.family != "unknown" or None, "authenticity": None}
    simple = family.family in SIMPLE
    if simple:
        # O tipo e a finalidade vêm do contexto fornecido pelo vendedor.
        signals.pop("brand")
        signals.pop("model")
        signals["category"] = bool(p.category) or None
        signals["subcategory"] = bool(sub) or None
    for key in required:
        signals[key] = bool(profile.get(key)) or None
    known = sum(bool(profile.get(k)) for k in required)
    hints = [k for k in required if k not in profile and k not in conflicts and len(inferred.get(k, {})) == 1]
    variant = any(profile.get(k) for k in ("capacity", "size", "color", "voltage", "pack", "gtin"))
    signals["variant"] = variant or None

    count = rating_volume(p)
    valid = type(p.rating) in (int, float) and 0 <= p.rating <= 5
    sampled = type(count) is int and count > 0
    signals["rating_average"] = valid or None
    signals["rating_count"] = sampled or None
    signals["rating"] = (p.rating >= 4 if sampled and valid else None)
    if p.rating is not None and not valid:
        conflicts.add("rating")
    if "rating_count" in conflicts:
        sampled = False
    dimensions = dict(
        identification=50 * sum(bool(signals[k]) for k in (
            ("category", "subcategory") if simple else ("brand", "model"))),
        specifications=(100 * known + 40 * len(hints)) / len(required),
        variant=100 if variant and "price_variant" not in conflicts else 0,
        content=40 * content.title + 35 * content.description + 25 * bool(content.url_valid),
        reviews=20 * p.rating * min(1, count / 20) if valid and sampled else 0,
        classification=100 if signals["family"] else 50 if sub and p.category else 0,
    )
    total = sum(w * v for w, v in zip(weights(settings.quality_weights), dimensions.values())) / 100
    relevance = ({"main": 60, "accessory": 35, "part": 20}.get(family.role, 0)
                 + 20 * bool(p.category or p.category_key != "other") + 20 * bool(sub))
    positive = [k for k, v in signals.items() if v is True and k not in conflicts]
    positive.extend("inferred_" + k for k in hints)
    unknown = [k for k, v in signals.items() if v is None and k not in conflicts]
    negative = [k for k, v in signals.items() if v is False]
    return Quality(round(total, 2), round(100 * (1 - len(unknown) / len(signals)), 2),
                   relevance, dimensions, tuple(positive), tuple(negative), tuple(unknown),
                   tuple(sorted(conflicts)), context,
                   "conflitante" if conflicts else "insuficiente" if not valid or not sampled
                   else "indícios favoráveis" if p.rating >= 4 else "indícios negativos")
