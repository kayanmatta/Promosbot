"""Taxonomia independente. IDs estáveis também servem como filtros de grupo."""
import re

from utils import normalize

LABELS = {
    "hardware": "Hardware", "games": "Games", "peripherals": "Periféricos",
    "phones": "Celulares", "electronics": "Eletrônicos", "computing": "Informática",
    "home": "Casa e decoração", "appliances": "Eletrodomésticos",
    "small_appliances": "Eletroportáteis", "beauty": "Beleza e cuidados pessoais",
    "fashion": "Moda e acessórios", "sports": "Esportes e fitness",
    "tools": "Ferramentas", "other": "Outros",
}
NAMES = {normalize(name): key for key, name in LABELS.items()}
NAMES.update({"beauty": "beauty", "home & living": "home", "smartphones": "phones",
              "computers & accessories": "computing", "video games": "games"})

TERMS = {
    "hardware": "placa de video|placa mae|processador|ssd|memoria ram",
    "games": "playstation|xbox|nintendo switch|videogame|ps5",
    "peripherals": "teclado|mouse|headset|webcam",
    "phones": "smartphone|celular|iphone",
    "electronics": "televisor|smart tv|fone de ouvido|caixa de som",
    "computing": "notebook|desktop|computador",
    "home": "sofa|cortina|tapete|edredom",
    "appliances": "geladeira|refrigerador|lavadora|fogao",
    "small_appliances": "air fryer|fritadeira eletrica|liquidificador|cafeteira",
    "beauty": "shampoo|perfume|hidratante",
    "fashion": "camiseta|vestido|calca jeans",
    "sports": "halter|bicicleta|esteira ergometrica",
    "tools": "furadeira|parafusadeira|serra circular",
}
PATTERNS = {key: re.compile(r"\b(?:" + words + r")\b") for key, words in TERMS.items()}


def classify(title, category=None):
    if isinstance(category, str):
        mapped = NAMES.get(normalize(category.strip()))
        if mapped:
            return mapped
    text = re.sub("[^a-z0-9]+", " ", normalize(title)) if isinstance(title, str) else ""
    if re.search(r"\b(capa|capinha|pelicula|suporte|cabo|adaptador|peca|carregador)\b", text):
        return "other"
    matches = [key for key, pattern in PATTERNS.items() if pattern.search(text)]
    return matches[0] if len(matches) == 1 else "other"
