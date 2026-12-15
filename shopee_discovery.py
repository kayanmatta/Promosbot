"""Rotas locais de um único CSV. O tema continua sujeito à validação final."""
from collections import Counter

from find_collections import policy
from finds import title_terms
from utils import normalize


def matches_category(row, level, allowed):
    if not allowed:
        return True
    name = normalize(row.get(f"global_category{level}", "").strip())
    ids = {row.get(key, "").strip() for key in (f"global_category{level}_id", f"global_catid{level}")} - {""}
    return name in allowed or (len(ids) == 1 and bool(ids & allowed))


class Routes:
    def __init__(self, settings, mode, *, shadow=False):
        self.settings = settings
        self.theme = policy(settings.finds_collection).theme
        self.shadow = shadow
        self.queries = settings.shopee_find_queries
        self.global_exclude = tuple(set(settings.exclude_words + settings.shopee_exclude))
        self.rules = {}
        self.funnel = {}
        for key, categories, subs, exclude in (
            ("promocoes", settings.shopee_categories, settings.shopee_subcategories, settings.shopee_promo_exclude),
            ("achadinhos", settings.shopee_find_categories, settings.shopee_find_subcategories,
             settings.shopee_find_exclude),
        ):
            if mode in (key, "hibrido"):
                self.rules[key] = (set(map(normalize, categories)), set(map(normalize, subs)), exclude)
                self.funnel[key] = Counter()

    def classify(self, row, common, promo_queries):
        from collectors import matches_queries, excluded_word
        from utils import parse_brl

        title = row.get("title", "").strip()
        eligible = []
        reasons = []
        for key, (categories, subs, exclude) in self.rules.items():
            stats = self.funnel[key]
            stats["lidas"] += 1
            reason = common
            if not reason:
                queries = promo_queries if key == "promocoes" else self.queries
                if not matches_queries(title, queries):
                    reason = "fora da consulta"
                elif key == "achadinhos" and not title_terms(title, self.theme):
                    reason = "fora do tema"
                elif key == "achadinhos" and not self.theme.minimum <= min(
                        parse_brl(row.get("price")), parse_brl(row.get("sale_price")) or float("inf")
                ) <= self.theme.maximum:
                    reason = "fora da faixa temática"
                elif not matches_category(row, 1, categories):
                    reason = "categoria"
                elif not matches_category(row, 2, subs):
                    reason = "subcategoria"
                elif excluded_word(title, self.global_exclude):
                    reason = "exclusão global"
                elif excluded_word(title, exclude):
                    reason = "exclusão específica"
            stats[reason or "candidatas"] += 1
            if reason:
                reasons.append(reason)
            else:
                eligible.append(key)
        return eligible, None if eligible else reasons[0]
