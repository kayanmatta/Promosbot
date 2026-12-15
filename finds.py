"""Classificação temática local. Uma correspondência não autoriza publicação."""
import math
import re
from dataclasses import dataclass

from availability import availability, publishable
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


def identify(p, theme, settings, now):
    if (not p.is_valid() or not p.source or not math.isfinite(p.price)
            or not theme.minimum <= p.price <= theme.maximum or p.recheck_after
            or p.refresh_failed or p.fetched_at > now
            or not publishable(availability(p, settings, now))
            or theme.categories and p.category_key not in theme.categories):
        return None
    title = " " + words(p.title) + " "
    matches = []
    for term in theme.keywords:
        term = words(term)
        if f" {term} " in title and not re.search(
                rf" (?:sem|exceto|nao inclui|compativel com|refil para|capa para) {term} ", title):
            matches.append(term)
    if not matches:
        return None
    reasons = ["faixa_anunciada", "termo_no_titulo"]
    if theme.categories:
        reasons.append("categoria_compativel")
    return Match(theme, tuple(sorted(set(matches))), tuple(reasons))
