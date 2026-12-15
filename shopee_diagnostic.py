"""Perfil agregado do CSV, anterior aos filtros comerciais e sem persistência."""
import csv
import io
import math
import re
from collections import Counter

from collectors import CollectorError, ShopeeFeedCollector, _norm_key, _ShopeeFormat
from config import Settings
from content_readiness import image_reference
from destinations import allowed_url
from families import classify_family
from limits import feed_content, limits
from outbound import parse_url
from shopee_evidence import ATTRIBUTE, CATEGORY_IDS, enrich, field_name, scalar
from telegram_lab import feed_diagnostic
from utils import parse_brl


PUBLIC = {
    "title", "description", "price", "sale_price", "item_rating", "itemid",
    "product_link", "product_short_link", "discount_percentage", ATTRIBUTE,
    "global_category1", "global_category2", "currency", "currency_id", "currency_code",
    *(alias for aliases in CATEGORY_IDS.values() for alias in aliases),
}


def header(key, index):
    if key in PUBLIC or field_name(key) or re.fullmatch(r"image_link(?:_\d{1,2})?", key):
        return key
    return f"campo_{index}"


def inspect_cell(key, text, shape):
    if key == ATTRIBUTE:
        return shape, shape in ("objeto", "objeto_aninhado", "lista_nome_valor",
                                 "lista_de_objetos", "lista_sem_mapeamento")
    if key in ("price", "sale_price"):
        price = parse_brl(text)
        return ("monetário", True) if price and math.isfinite(price) else ("texto", False)
    if key in ("product_link", "product_short_link"):
        return "URL", allowed_url("shopee", text, affiliate=key == "product_short_link")
    if key.startswith("image_link"):
        return "URL", image_reference(text)
    if re.fullmatch(r"[+-]?\d+", text):
        kind = "inteiro"
    elif re.fullmatch(r"[+-]?\d+[.,]\d+", text):
        kind = "decimal"
    else:
        kind = "texto"
    if key in ("item_rating", "discount_percentage"):
        try:
            return kind, 0 <= float(text) <= (5 if key == "item_rating" else 100)
        except ValueError:
            return kind, False
    if key in ("currency", "currency_id", "currency_code"):
        return kind, text.upper() == "BRL"
    for field, aliases in CATEGORY_IDS.items():
        if key in aliases:
            return kind, scalar(field, text) is not None
    field = field_name(key)
    return kind, scalar(field, text) is not None if field else text.isprintable()


class Diagnostic(ShopeeFeedCollector):
    def _read(self, raw, stats):
        reader = csv.reader(io.StringIO(feed_content(raw).decode("utf-8-sig")), strict=True)
        keys = [_norm_key(k) for k in next(reader, [])]
        if (not keys or len(keys) > 256 or len(set(keys)) != len(keys)
                or not set(keys).intersection(PUBLIC)):
            raise _ShopeeFormat("header")
        types = {k: Counter() for k in keys}
        valid = Counter()
        families = Counter()
        conflicts = Counter()
        attributes = Counter()
        malformed = 0
        for values in reader:
            self.budget.check()
            if not values:
                continue
            if self.rows_read >= self.budget.policy.products:
                self.budget.truncated = True
                break
            self.rows_read += 1
            if len(values) != len(keys):
                malformed += 1
                continue
            row = dict(zip(keys, (v.strip() for v in values)))
            families[classify_family(row.get('title')).family] += 1
            evidence = enrich(row)
            conflicts.update(evidence["ambiguous"])
            attributes.update(k for k, v in evidence["explicit"].items()
                              if v["origin"].startswith(ATTRIBUTE + "."))
            for key, value in row.items():
                if value:
                    kind, ok = inspect_cell(key, value, evidence["attributes_format"])
                    types[key][kind] += 1
                    valid[key] += int(ok)
        if not self.rows_read:
            raise _ShopeeFormat("rows")
        print(f"Linhas analisadas {self.rows_read} • desalinhadas {malformed} • "
              f"amostra limitada {'sim' if self.budget.truncated else 'não'}")
        for index, key in enumerate(keys, 1):
            filled = sum(types[key].values())
            print(f"{index} {header(key, index)} • preenchimento {100*filled/self.rows_read:.1f}% "
                  f"• válidos {valid[key]} • tipos {dict(types[key])}")
        print("Atributos estruturados reconhecidos", dict(attributes))
        print("Ambiguidades", dict(conflicts))
        print("Famílias comerciais", dict(families))
        return []


def run():
    try:
        settings = Settings.from_env(read_only=True)
        url = settings.shopee_feed_url
        if not url.startswith("https://") or settings.downloads.errors() or settings.collection.errors():
            raise ValueError
        parse_url(url)
    except (ValueError, OSError):
        print("Confira SHOPEE_FEED_URL e os limites de coleta e download.")
        return 2
    source = Diagnostic(url, [])
    source.policy = settings.collection
    token = limits.set(settings.downloads)
    try:
        source.collect()
    except CollectorError as exc:
        print(feed_diagnostic(exc))
        return 1
    finally:
        limits.reset(token)
    return 0
