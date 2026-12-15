"""Diversidade local de ofertas admitidas. Não grava vínculos nem muda o cooldown."""
from bisect import bisect_right
from collections import Counter
from itertools import islice

from identity import normalized
from matching import evidence, guards
from priority import category
from selection import associations
from utils import normalize


def features(p, canonical, theme):
    profile = normalized(p)
    family = p.commercial_family
    facts = p.enrichment.get("explicit", {})
    extra = p.enrichment.get("normalized", {})
    brand = profile.get("brand") or extra.get("brand")
    model = profile.get("model") or extra.get("model")
    sub = facts.get("subcategory_id") or facts.get("subcategory") or {}
    sub = normalize(str(sub.get("value", "")))
    features = {
        "família": (family.family, 9),
        "grupo": (family.group, 4),
        "categoria": (category(p), 3),
        "subcategoria": ((p.source, sub) if sub else None, 4),
        "marca": (brand, 3),
        "modelo": ((brand, model) if model else None, 7),
        "faixa": (bisect_right((50, 200, 1000), p.price), 1),
        "fonte": (p.source, 2),
        "tema": (theme, 4),
        "papel": (family.role, 1 if family.role == "main" else 3),
    }
    signals = [((key, value), weight) for key, (value, weight) in features.items()
               if value is not None and value != "unknown" and value != (p.source, None)]
    keys = {("anúncio", p.dedupe_key)}
    if canonical:
        keys.add(("canônico", canonical))
    # Apenas no lote: mesma prova forte e mesmos atributos, exceto a categoria da loja.
    if evidence(profile)[1] == "alta":
        profile.pop("category")
        keys.add(("variante", tuple(sorted(profile.items())), tuple(guards(p.title))))
    return signals, keys


def order(conn, entries, consumed, now, themes, metrics):
    """Lê janelas limitadas. Só o consumo confirmado ou incerto ocupa uma posição."""
    stream = iter(entries)
    counts = Counter()
    seen = set()
    while batch := list(islice(stream, 150)):
        pool = {}
        products = [entry[0] for entry in batch]
        for index, (p, canonical, _, recent) in enumerate(associations(conn, products, now)):
            signals, keys = features(p, canonical, themes.get(p.dedupe_key))
            pool[index] = (index + 3 * min(3, recent), signals, keys)
        while pool:
            def penalty(i):
                base, signals, _ = pool[i]
                return base + sum(weight * counts[key] for key, weight in signals), i

            i = min(pool, key=penalty)
            _, signals, keys = pool.pop(i)
            if keys & seen:
                metrics["equivalentes"] += 1
                continue
            entry = batch[i]
            yield entry
            if entry[0].dedupe_key in consumed:
                seen.update(keys)
                counts.update(key for key, _ in signals)
