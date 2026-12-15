"""Classificação temática local. Uma correspondência não autoriza publicação."""
import math
import re
from dataclasses import dataclass
from functools import lru_cache

from availability import availability, expires_at, lifetime, publishable
from ranking import Score, bound, rating_volume, weights
from categories import LABELS
from utils import normalize


def words(text):
    return " ".join(re.findall(r"[a-z0-9]+", normalize(text)))


@dataclass(frozen=True)
class Theme:
    name: str
    keywords: tuple
    categories: tuple = ()
    minimum: float = 0
    maximum: float = 100

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 80:
            raise ValueError("Tema inválido")
        for seq in (self.keywords, self.categories):
            if not isinstance(seq, (list, tuple)) or len(seq) > 40 or any(
                    not isinstance(x, str) or len(x) > 80 or not words(x) for x in seq):
                raise ValueError("Lista temática inválida")
        if not self.keywords or set(self.categories) - LABELS.keys():
            raise ValueError("Informe termos e categorias válidos")
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (self.minimum, self.maximum)
               ) or not 0 <= self.minimum < self.maximum:
            raise ValueError("Faixa inválida")


DEFAULT = Theme("Achadinhos até R$ 100", (
    "organizador", "suporte de celular", "luminária", "porta temperos", "mouse pad",
    "caixa organizadora", "caneca personalizada", "fita led", "hub usb", "escorredor",
))


@dataclass(frozen=True)
class Match:
    theme: Theme
    terms: tuple
    reasons: tuple


@lru_cache(maxsize=128)
def _keyword(text):
    term = words(text)
    return term, re.compile(rf" (?:sem|exceto|nao inclui|compativel com|refil para|capa para) {term} ")


def title_terms(text, theme):
    title = " " + words(text) + " "
    matches = []
    for text in theme.keywords:
        term, excluded = _keyword(text)
        if f" {term} " in title and not excluded.search(title):
            matches.append(term)
    return matches


def identify(p, theme, settings, now):
    if (not p.is_valid() or not p.source or not math.isfinite(p.price)
            or not theme.minimum <= p.price <= theme.maximum or p.recheck_after
            or p.refresh_failed or p.fetched_at > now
            or not publishable(availability(p, settings, now), settings.availability_policy)
            or theme.categories and p.category_key not in theme.categories):
        return None
    matches = title_terms(p.title, theme)
    if not matches:
        return None
    reasons = ["faixa_anunciada", "termo_no_titulo"]
    if theme.categories:
        reasons.append("categoria_compativel")
    return Match(theme, tuple(sorted(set(matches))), tuple(reasons))


def score_find(p, match, settings, now, *, content=None, local_file=False):
    theme = match.theme
    relative = (p.price - theme.minimum) / (theme.maximum - theme.minimum)
    price = bound(100 - 80 * max(0, relative - .4))
    relevance = 50 + 20 * bool(theme.categories) + 15 * any(" " in t for t in match.terms)
    relevance += 15 * (len(match.terms) > 1)
    markers = tuple(sorted(set(words(p.title).split()) & {
        "dobravel", "modular", "personalizada", "retratil", "multifuncional", "magnetico"
    }))
    evidence = 0
    reasons = list(match.reasons)
    if availability(p, settings, now) in ("available", "limited"):
        evidence += 30
        reasons.append("estoque_informado")
    count = rating_volume(p) if settings.admission_mode == "active" else p.rating_count
    if (type(p.rating) in (int, float) and 0 <= p.rating <= 5
            and (settings.admission_mode != "active" or count)):
        strength = min(1, math.log10(1 + count) / 2) if type(count) is int and count >= 0 else .25
        evidence += 10 * p.rating * strength
        reasons.append("nota_informada")
    rep = p.seller_reputation_pct
    if type(rep) in (int, float) and 0 <= rep <= 100:
        evidence += rep / 5
        reasons.append("reputacao_informada")
    fresh = None if local_file else bound(100 * ((expires_at(p, settings) - now) / lifetime(p, settings)))
    dims = dict(price=price, relevance=relevance, distinction=min(100, 60 * len(markers)),
                evidence=evidence, content=content, freshness=fresh)
    reasons.extend("indicio_" + x for x in markers)
    reasons.extend("termo_" + t for t in match.terms)
    total = sum(w * bound(v) for w, v in zip(weights(settings.finds_weights), dims.values())
                if v is not None) / 100
    return Score(round(bound(total), 4), dims, tuple(reasons))
