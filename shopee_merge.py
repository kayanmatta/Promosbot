"""Compara apenas anúncios repetidos com assinaturas distintas, sem emitir valores."""
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal

from identity import FIELDS
from shopee_evidence import ATTRIBUTE, LABELS, enrich, unique_object

# Somente nomes conhecidos chegam ao relatório. Campos desconhecidos continuam
# participando da comparação, mesmo quando o rótulo precisa ser anonimizado.
INFO = {"shop_rating", "like", "discount_percentage", "global_category3", "global_catid3"}
STOCK = {"availability", "stock", "available_quantity", "in_stock", "available"}
VISIBLE = set(FIELDS) | set(LABELS) | INFO | STOCK | {
    "title", "description", "price", "sale_price", "item_rating", "itemid",
    "product_link", "product_short_link", "currency", "currency_id", "currency_code",
    "global_category1", "global_category2", "global_catid1", "global_catid2",
    "global_category1_id", "global_category2_id", ATTRIBUTE, "cb_option",
    "model_ids", "model_names", "shop_name", "shop_id", "variant", "variant_id",
    "model_id", "sku", "seller_id", "status",
}
REQUIRED = {"title", "price", "product_link", "sale_price"}


def canonical(key, text):
    if key == ATTRIBUTE and len(text) <= 16384:
        try:
            value = json.loads(text, object_pairs_hook=unique_object)
            # A ordem dos objetos de atributos não identifica a variante.
            # Listas internas e pares posicionais de opções mantêm sua ordem.
            if isinstance(value, list) and all(isinstance(x, dict) for x in value):
                return tuple(sorted(json.dumps(x, sort_keys=True, allow_nan=False) for x in value))
            if isinstance(value, dict):
                return json.dumps(value, sort_keys=True, allow_nan=False)
        except (ValueError, RecursionError):
            pass
    if key in {"price", "sale_price", "item_rating", "shop_rating"}:
        if re.fullmatch(r"(?:R\$\s*)?[0-9]{1,16}(?:[.,][0-9]{1,6})?", text):
            return Decimal(text.removeprefix("R$").strip().replace(",", "."))
    if key in {"condition", "availability", "currency", "currency_id", "currency_code"}:
        return text.casefold()
    if key in {"capacity", "voltage", "ram", "power"}:
        return re.sub(r"(?<=\d)\s+(?=[a-z])", "", text.casefold())
    if key in {"title", "description"}:
        return " ".join(text.split())
    return text


class Comparison:
    def __init__(self):
        self.conflicts = Counter()
        self.info = defaultdict(Counter)
        self.blocked = set()
        self.pending = {}
        self.counted = defaultdict(set)
        self.remaining = 16 << 20
        self.limited = False

    def note(self, identity, key, reason):
        if (key, reason) in self.counted[identity]:
            return
        self.counted[identity].add((key, reason))
        label = key if key in VISIBLE or re.fullmatch(r"image_link(?:_\d{1,2})?", key) else "outros"
        if reason == "conflict":
            self.blocked.add(identity)
            self.conflicts[label] += 1
        else:
            self.info[reason][label] += 1

    def add(self, identity, row):
        # Ao atingir o orçamento, suspender a comparação inteira desse anúncio.
        cost = sum(128 + 4 * (len(k) + len(v)) for k, v in row.items())
        if (len(row) > 64 or cost > self.remaining
                or identity not in self.pending and len(self.pending) >= 4096):
            self.limited = True
            self.blocked.add(identity)
            return
        self.remaining -= cost
        current = {k: v.strip() for k, v in row.items()}
        if identity not in self.pending:
            self.pending[identity] = current
            return
        base = self.pending[identity]
        for key in base.keys() | current.keys():
            left, right = base.get(key, ""), current.get(key, "")
            if left == right:
                continue
            if not left or not right:
                reason = "missing_column" if key not in base or key not in current else "empty_value"
                self.note(identity, key, reason)
                # Nunca compor um preço de venda com dados de outra linha.
                if key in REQUIRED:
                    self.note(identity, key, "conflict")
                if right:
                    base[key] = right
            elif canonical(key, left) == canonical(key, right):
                self.note(identity, key, "representation")
            elif key in INFO or re.fullmatch(r"image_link(?:_\d{1,2})?", key):
                self.note(identity, key, "metadata")
            else:
                self.note(identity, key, "conflict")

    def finish(self, check=None):
        for identity, row in self.pending.items():
            if check:
                check()
            # Dados complementares também podem se contradizer por aliases.
            for field in enrich(row)["conflicts"]:
                if field in FIELDS:
                    self.note(identity, field, "conflict")
            for key in STOCK & row.keys():
                if row[key].casefold() in {"0", "false", "out of stock", "out_of_stock", "unavailable",
                                            "indisponível", "indisponivel", "removed", "sold_out"}:
                    self.note(identity, key, "conflict")
