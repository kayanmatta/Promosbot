"""Famílias comerciais para análise. Nenhum resultado confirma qualidade ou identidade."""
import re
from dataclasses import dataclass

from categories import classify
from matching import guards
from utils import normalize


@dataclass(frozen=True)
class Family:
    family: str
    group: str
    role: str
    evidence: tuple[str, ...]
    reason: str
    category: str


def words(pattern):
    return re.compile(r"\b(?:" + pattern + r")\b")


# O grupo pode reunir famílias distintas para análise futura de concentração.
RULES = {
    "earphones": ("personal_audio", r"fones?|ear ?buds?|earphones?|in ear|kz zsn pro 2"),
    "headphones": ("personal_audio", r"head ?phones?|jbl tune 520 ?bt"),
    "headset": ("personal_audio", r"head ?sets?"),
    "smartwatch": ("wearables", r"smart ?watch(?:es)?|relogios? inteligentes?"),
    "ssd": ("storage", r"ssd|solid state drive|disco de estado solido"),
    "mouse": ("peripherals", r"mouse|computer mice"),
    "keyboard": ("peripherals", r"teclados?|keyboards?"),
    "gamepad": ("gaming", r"game ?pads?|joysticks?|controle (?:sem fio )?(?:para |de )?(?:ps[45]|xbox|switch|videogame)|game controller"),
    "console": ("gaming", r"consoles? (?:de jogos|ps[45]|xbox)|game console|videogame"),
    "monitor_light": ("lighting", r"luminaria (?:led )?(?:para |de )?monitor|monitor light bar"),
    "lamp": ("lighting", r"abajur|luminaria|desk lamp|table lamp"),
    "organizer": ("organization", r"organizadora?s?|organizers?|storage bins?"),
    "shelf": ("organization", r"prateleiras?|shelf|shelves"),
    "curtain": ("decor", r"cortinas?|curtains?"),
    "rug": ("decor", r"tapetes?|rugs?"),
    "cookware": ("kitchen", r"frigideiras?|frying pans?|panelas?"),
    "air_fryer": ("kitchen", r"air ?fryers?|fritadeira (?:eletrica|sem oleo)"),
    "blender": ("kitchen", r"liquidificadores?|liquidificador|blenders?"),
    "fridge": ("appliances", r"geladeiras?|refrigerador|refrigerators?|fridge"),
    "drill": ("power_tools", r"furadeiras?|(?:power |cordless )?drills?"),
    "driver": ("power_tools", r"parafusadeiras?|electric screwdriver"),
    "pet_bed": ("pets", r"pet bed|(?:caminha|cama) (?:para |de )?(?:pets?|caes|gatos?|cachorros?)"),
    "pet_feeder": ("pets", r"comedouros?|pet feeder|dog bowl|cat bowl"),
    "scratcher": ("pets", r"arranhadores?|arranhador|scratching post"),
}
PATTERNS = {key: words(pattern) for key, (_, pattern) in RULES.items()}
PART = words(r"reposicao|replacement|spare parts?|ear ?pads?|almofadas? (?:para |de )?(?:fone|headset)|"
             r"pecas? (?:de|para)|bateria para|refil|reparo")
ACCESSORY = words(r"capas?|capinhas?|cases?|protetor|peliculas?|suporte|adaptador|carregador|"
                  r"acessorios?|accessor(?:y|ies)|pulseiras?|watch bands?|cabos?|cable|"
                  r"estojos?|mouse ?pad|enclosure|ponteiras?|ear tips?|filtro para|holder")
BUNDLE = words("com|with|mais")
REFERENCE = words(r"compativel com|compatible with|para|for")


def classify_family(title, category=None):
    text = re.sub("[^a-z0-9]+", " ", normalize(title[:1024])).strip() if isinstance(title, str) else ""
    broad = classify(text, category)

    def result(key, role, hits, reason):
        group = RULES[key][0] if key in RULES else key
        return Family(key, group, role, tuple(sorted(set(hits))), reason, broad)

    matches = {key: m for key, rule in PATTERNS.items() if (m := rule.search(text))}
    if "monitor_light" in matches:
        matches.pop("lamp", None)
    if "gamepad" in matches and matches["gamepad"].group().endswith("videogame"):
        matches.pop("console", None)
    if "earphones" in matches and ("headphones" in matches or "headset" in matches):
        if matches["earphones"].group() in ("fone", "fones"):
            matches.pop("earphones")
    hits = [m.group() for m in matches.values()]
    for pattern, key, role in ((PART, "replacement", "part"), (ACCESSORY, "accessory", "accessory")):
        marker = pattern.search(text)
        if marker:
            evidence = [marker.group(), *hits]
            if any(BUNDLE.search(text[m.end():marker.start()]) for m in matches.values()):
                return result("unknown", "unknown", evidence, "possível conjunto")
            return result(key, role, evidence, "marcador de peça ou acessório")
    if len(matches) != 1:
        return result("unknown", "unknown", hits, "múltiplas famílias" if hits else "sem evidência específica")
    key, match = next(iter(matches.items()))
    if REFERENCE.search(text[:match.start()]) or "compativel" in guards(text[:match.start()]):
        return result("unknown", "unknown", hits, "possível referência de compatibilidade")
    role = "accessory" if key == "monitor_light" else "main"
    return result(key, role, hits, "termo específico no título")
