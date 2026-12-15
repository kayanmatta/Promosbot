"""Agregados limitados. Somente exemplos de vocabulário público com opção explícita."""
import re
from collections import Counter

from families import classify_family
from shopee_evidence import field_name


KEY_WORDS = set("""
attribute attributes attr attrs item product global display original localized translation translated
val vals enum option optionid optionname valueid valuename attrid attrname attrvalue
normalized normal raw local en pt br lang language free custom typed text input selected
name names label key id ids value values list unit units type data info options option input
brand model specification specifications spec specs variation variations variant variants category
is mandatory required custom multi select text string index order status group parent child children
size color colour capacity voltage material dimension weight length width height sku description
marca modelo tamanho cor capacidade voltagem nome valor atributo atributos lista unidade
""".split())
SAFE_VALUES = {"marca", "modelo", "brand", "model", "tamanho", "cor", "color", "size",
               "material", "preto", "branco", "azul", "black", "white", "sim", "não",
               "metal", "plástico", "algodão", "bivolt", "127v", "220v"}
PRIVATE = re.compile(r"secret|token|password|senha|private|api.?key|whatsapp|https?|www|@|[=:?\\]|"
                     r"\w\.\w|\d(?:[\s().+-]*\d){6}|[a-z0-9]{24}", re.I)
TYPES = {dict: "objeto", list: "lista", str: "texto", int: "inteiro", float: "decimal",
         bool: "booleano", type(None): "nulo"}


def safe_key(key):
    if not re.fullmatch("[a-zA-Z_]{1,50}", key):
        return "?"
    parts = re.sub("([a-z])([A-Z])", r"\1_\2", key).lower().split("_")
    return key if set(parts) <= KEY_WORDS or field_name(key) else "?"


def preview_title(text, limit=72):
    # Aceitar decimais sem liberar URLs ou contatos.
    text = " ".join(text.split())
    check = re.sub(r"(?<=\d)\.(?=\d)", ",", text)
    if PRIVATE.search(check) or re.search(r"\d(?:[,. -]*\d){6}", text):
        return "(oculto)"
    return " ".join(re.findall(r"[A-Za-z\u00c0-\u00ff0-9]+(?:[.\u2010\u2011\u2013-][A-Za-z\u00c0-\u00ff0-9]+)*", text))[:limit] or "(oculto)"


def label(text, limit=60):
    if not text or PRIVATE.search(text) or not text.isprintable():
        return "(oculto)" if text else "(ausente)"
    return " ".join(re.findall(r"[A-Za-zÀ-ÿ0-9]+", text))[:limit] or "(oculto)"


def count(counter, key):
    counter[key if key in counter or len(counter) < 128 else "(outros)"] += 1


class Profile:
    def __init__(self, examples):
        self.limit = examples
        self.paths = Counter()
        self.hints = Counter()
        self.structures = []
        self.examples = []
        self.titles = []
        self.categories = [Counter(), Counter()]
        self.unknown = Counter()
        self.unknown_categories = Counter()
        self.masked = {}
        self.suggestions = Counter()
        self.lengths = Counter()
        self.legacy = Counter()
        self.states = Counter()
        self.clipped = 0

    def observe(self, obj):
        paths = set()
        hints = set()
        nodes = 0
        clipped = False

        def walk(value, path, depth):
            nonlocal nodes, clipped
            nodes += 1
            paths.add(f"{path} ({TYPES[type(value)]})")
            if not isinstance(value, (dict, list)):
                return
            if depth >= 6:
                clipped = True
                return
            entries = value.items() if isinstance(value, dict) else enumerate(value)
            for key, child in entries:
                if nodes >= 256:
                    clipped = True
                    return
                suffix = "[]"
                if isinstance(key, str):
                    name = safe_key(key)
                    if name == "?" and len(key) <= 80 and (key in self.masked or len(self.masked) < 64):
                        name = self.masked.setdefault(key, f"campo_{len(self.masked)+1}")
                    suffix = "." + name
                    if (len(self.examples) < self.limit and isinstance(child, str)
                            and child.lower() in SAFE_VALUES and name not in ("attr_id", "status")):
                        pair = (path + suffix, child.lower())
                        if pair not in self.examples:
                            self.examples.append(pair)
                    if field_name(key):
                        hints.add(field_name(key))
                    if key.lower().endswith(("name", "label", "key")) and isinstance(child, str):
                        candidate = field_name(child)
                        if candidate:
                            hints.add(candidate)
                walk(child, path + suffix, depth + 1)

        walk(obj, "$", 0)
        self.clipped += clipped
        for path in sorted(paths):
            count(self.paths, path)
        self.hints.update(sorted(hints))
        if isinstance(obj, (dict, list)) and obj and len(self.structures) < self.limit:
            example = sorted(paths)[:12]
            if example not in self.structures:
                self.structures.append(example)

    def record(self, row, evidence):
        raw = row.get("description", "")
        if "description" in row:
            self.states[evidence["description_status"]] += 1
        if raw:
            bucket = next((n for n in (100, 500, 2048, 16384) if len(raw) <= n), None)
            self.lengths[f"até {bucket}" if bucket else ">16384"] += 1
            if not raw.isprintable():
                reasons = {"quebra de linha" if c in "\r\n" else "tabulação" if c == "\t"
                           else "outro caractere não imprimível" for c in raw if not c.isprintable()}
                self.legacy["total"] += 1
                self.legacy.update(sorted(reasons))
        title = row.get("title", "")
        result = classify_family(title, row.get("global_category1"))
        labels = []
        for level, field in enumerate(("category_id", "subcategory_id"), 1):
            category = row.get(f"global_category{level}", "")
            code = evidence["explicit"].get(field, {}).get("value", "")
            code = code if re.fullmatch("[0-9]{1,12}", code) else "?"
            labels.append(f"{code} {label(category)}")
            count(self.categories[level-1], labels[-1])
        if result.family == "unknown":
            self.unknown[result.reason] += 1
            count(self.unknown_categories, " / ".join(labels))
            # Uma subcategoria específica é apenas pista para posterior revisão.
            sub = evidence["explicit"].get("subcategory", {}).get("value", "")
            hint = classify_family(sub)
            if hint.family != "unknown":
                self.suggestions[hint.family] += 1
            if len(self.titles) < self.limit and title and not PRIVATE.search(title):
                example = label(title, 72)
                if example != "(oculto)" and example not in self.titles:
                    self.titles.append(example)
        return result.family

    def report(self):
        print("Caminhos JSON por linha (até 40)", dict(self.paths.most_common(40)))
        print("Estruturas com percurso limitado", self.clipped)
        print("Pistas de rótulos por linha, sem confirmação", dict(self.hints))
        print("Descrições por estado", dict(self.states))
        print("Comprimento bruto por faixa exclusiva", dict(self.lengths))
        print("Rejeições antigas por isprintable (motivos podem coexistir)", dict(self.legacy))
        for i, counts in enumerate(self.categories, 1):
            print(f"global_category{i} por ID e nome (até 30)", dict(counts.most_common(30)))
        print("Categorias entre desconhecidos (até 20)", dict(self.unknown_categories.most_common(20)))
        print("Motivos de família desconhecida", dict(self.unknown))
        print("Sugestões pela subcategoria entre desconhecidos", dict(self.suggestions))
        for path, value in self.examples:
            print("Exemplo de vocabulário sem mapeamento", path, value)
        for example in self.structures:
            print("Exemplo estrutural", example)
        for example in self.titles:
            print("Título desconhecido sanitizado", example)
