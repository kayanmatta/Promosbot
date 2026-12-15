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
from shopee_profile import Profile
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


def csv_rows(data, budget):
    with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline="") as stream:
        for row in csv.reader(stream, strict=True):
            budget.check()
            if row:
                yield row


class Diagnostic(ShopeeFeedCollector):
    sample_size = None
    examples = 0

    def sample(self, reader, data):
        if self.sample_size is None:
            for index, row in enumerate(reader):
                if index >= self.budget.policy.products:
                    self.budget.truncated = True
                    break
                yield row
            return
        total = sum(1 for _ in reader)
        size = min(total, self.sample_size)
        self.budget.truncated = size < total
        print(f"Amostra sistemática de {size} entre {total} registros")
        if size:
            rows = csv_rows(data, self.budget)
            next(rows)
            # Centro de cada intervalo, sem guardar linhas ou índices em memória.
            target = 0
            for index, row in enumerate(rows):
                if index == (2 * target + 1) * total // (2 * size):
                    yield row
                    target += 1
                    if target == size:
                        break

    def _read(self, raw, stats):
        data = feed_content(raw)
        reader = csv_rows(data, self.budget)
        profile = Profile(self.examples)
        pending = Counter()
        invalid = Counter()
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
        for values in self.sample(reader, data):
            self.rows_read += 1
            if len(values) != len(keys):
                malformed += 1
                continue
            row = dict(zip(keys, (v.strip() for v in values)))
            evidence = enrich(row, profile.observe)
            families[profile.record(row, evidence)] += 1
            conflicts.update(evidence["ambiguous"])
            recognized = [k for k, v in evidence["explicit"].items()
                          if v["origin"].startswith(ATTRIBUTE + ".")]
            attributes.update(recognized)
            for key, value in row.items():
                if value:
                    if key == "description":
                        kind, ok = evidence["description_status"], bool(evidence["description"])
                    else:
                        kind, ok = inspect_cell(key, value, evidence["attributes_format"])
                    if key == ATTRIBUTE and (kind in ("texto", "excessivo") or
                                             (ok and not recognized)):
                        pending[key] += 1
                    elif not ok:
                        invalid[key] += 1
                    elif header(key, 0) == "campo_0":
                        pending[key] += 1
                    types[key][kind] += 1
                    valid[key] += int(ok)
        self.budget.check()
        if not self.rows_read:
            raise _ShopeeFormat("rows")
        print(f"Linhas analisadas {self.rows_read} • desalinhadas {malformed} • "
              f"amostra limitada {'sim' if self.budget.truncated else 'não'}")
        for index, key in enumerate(keys, 1):
            filled = sum(types[key].values())
            print(f"{index} {header(key, index)} • preenchimento {100*filled/self.rows_read:.1f}% "
                  f"• válidos {valid[key]} • tipos {dict(types[key])} "
                  f"• vazios {self.rows_read-malformed-filled} • inválidos {invalid[key]} "
                  f"• sem interpretação {pending[key]}")
        missing = {"item_rating", "brand", "model", "sold_count", "rating_count",
                   "seller_reputation_pct", "description", ATTRIBUTE} - set(keys)
        print("Sem coluna direta", sorted(missing))
        print("Descontos informados pela fonte. Economia histórica não avaliada.")
        profile.report()
        print("Atributos estruturados reconhecidos", dict(attributes))
        print("Ambiguidades", dict(conflicts))
        print("Famílias comerciais", dict(families))
        return []


def run(sample_size=None, examples=0):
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
    source.sample_size = sample_size
    source.examples = examples
    token = limits.set(settings.downloads)
    try:
        source.collect()
    except CollectorError as exc:
        print(feed_diagnostic(exc))
        return 1
    finally:
        limits.reset(token)
    return 0
