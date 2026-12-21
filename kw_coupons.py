"""Conservative coupon parsing and SQLite persistence for KW Promos."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import os
import re
import sqlite3
import time as clock
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

BRAZIL_TZ = timezone(timedelta(hours=-3))
DEFAULT_SEM_VALIDADE_HORAS = 48.0


def sem_validade_horas() -> float:
    """TTL configuravel para cupom sem validade escrita na mensagem."""
    try:
        horas = float(os.environ.get("KW_CUPOM_SEM_VALIDADE_HORAS", "48"))
    except (TypeError, ValueError):
        return DEFAULT_SEM_VALIDADE_HORAS
    return horas if horas > 0 else DEFAULT_SEM_VALIDADE_HORAS


CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{3,21}$")
LINK_RE = re.compile(r"https?://[^\s<>\"'`]+", re.I)

BLACKLIST = {
    "ABAIXO", "ACIMA", "AGORA", "AMAZON", "APLICADO", "APLIQUE", "ATIVO",
    "AUTOMATICO", "BAIXO", "BR", "CARRINHO", "CASHBACK", "CODIGO", "COM",
    "COMPRA", "CUPOM", "CUPONS", "DA", "DESCONTO", "DISPONIVEL", "DO",
    "EXCLUSIVA", "EXCLUSIVO", "FRETE", "GRATIS", "HTTPS", "HTTP", "LINK",
    "LOJA", "MELI", "MERCADO", "LIVRE", "MINIMA", "NOVA", "NOVO", "OFF",
    "OFERTA", "PAGINA", "PARA", "PROMOCIONAL", "PROMOCAO", "PRODUTO", "R$",
    "SHOPEE", "SITE", "VALIDA", "VALIDADE", "VALIDO", "WWW", "ESPECIAL",
    "IMPERDIVEL", "CARTAO", "PRODUTOS", "SELECIONADOS", "CONFIRA", "OFERTAS",
    "CUPOMESPECIAL", "APROVEITE", "PROMO", "PROMOCAO", "MELHOR", "DESCONTOS",
}

CODE_PATTERNS = (
    re.compile(
        r"\b(?:cupom(?:\s+de\s+desconto)?|c[oó]digo(?:\s+promocional)?)"
        r"\s*(?:[:#-]\s*|\s+)[`\"'*_]*([A-Za-z0-9][A-Za-z0-9_-]{3,21})\b",
        re.I,
    ),
    re.compile(r"🎟️?\s*([A-Za-z0-9][A-Za-z0-9_-]{3,21})\s*(?=👉|➡|\b)", re.I),
)
UPPER_CODE_RE = re.compile(r"\b[A-Z][A-Z0-9_-]{3,21}\b")
EXPIRED_RE = re.compile(
    r"\b(?:esgotou|esgotad[oa]|acabou|expirou|expirad[oa]|encerrad[oa]|j[aá]\s+era|"
    r"sem\s+estoque|n[aã]o\s+funciona\s+mais)\b",
    re.I,
)
COUPON_WORD_RE = re.compile(r"\b(?:cupom|cupons|c[oó]digo)\b", re.I)
# Esteira KW: so estas tres plataformas cruzam com oferta. Cupom de outra
# loja (Centauro, Netshoes...) fica registrado como ignorado, fora dos
# ativos utilizaveis e do cruzamento.
LOJAS_ESTEIRA = ("mercadolivre", "amazon", "shopee")
STORE_WORDS = {
    "mercadolivre": ("mercado livre", "mercadolivre", "meli"),
    "amazon": ("amazon", "amzn"),
    "shopee": ("shopee", "shope.ee"),
    "centauro": ("centauro",),
    "netshoes": ("netshoes",),
    "magalu": ("magalu", "magazine luiza"),
    "casasbahia": ("casas bahia",),
    "pontofrio": ("ponto frio", "pontofrio"),
    "extra": ("extra.com",),
    "americanas": ("americanas",),
    "submarino": ("submarino",),
    "kabum": ("kabum", "kaBuM"),
    "pichau": ("pichau",),
    "terabyteshop": ("terabyteshop", "terabyte shop"),
    "shein": ("shein",),
    "aliexpress": ("aliexpress",),
    "nike": ("nike.com", "loja nike", "site da nike"),
    "adidas": ("adidas.com", "loja adidas", "site da adidas"),
    "renner": ("renner",),
    "riachuelo": ("riachuelo",),
    "cea": ("c&a", "cea.com"),
    "dafiti": ("dafiti",),
    "zattini": ("zattini",),
    "nike-store": ("nike store",),
}
# Dominio -> loja. Encurtador conhecido de loja entra aqui (tidd.ly e o
# encurtador usado nas ofertas da Centauro nos grupos).
HOST_STORE = {
    "meli.la": "mercadolivre",
    "amzn.to": "amazon",
    "link.amazon": "amazon",
    "s.shopee.com.br": "shopee",
    "shope.ee": "shopee",
    "tidd.ly": "centauro",
}
HOST_SUFFIX_STORE = (
    ("mercadolivre.com.br", "mercadolivre"),
    ("amazon.com.br", "amazon"), ("amazon.com", "amazon"),
    ("shopee.com.br", "shopee"),
    ("centauro.com.br", "centauro"),
    ("netshoes.com.br", "netshoes"),
    ("magazineluiza.com.br", "magalu"), ("magalu.com", "magalu"),
    ("casasbahia.com.br", "casasbahia"),
    ("pontofrio.com.br", "pontofrio"),
    ("extra.com.br", "extra"),
    ("americanas.com.br", "americanas"),
    ("submarino.com.br", "submarino"),
    ("kabum.com.br", "kabum"),
    ("pichau.com.br", "pichau"),
    ("terabyteshop.com.br", "terabyteshop"),
    ("shein.com", "shein"),
    ("aliexpress.com", "aliexpress"),
    ("nike.com.br", "nike"),
    ("adidas.com.br", "adidas"),
    ("lojasrenner.com.br", "renner"),
    ("riachuelo.com.br", "riachuelo"),
    ("cea.com.br", "cea"),
    ("dafiti.com.br", "dafiti"),
    ("zattini.com.br", "zattini"),
)
# Escopo: categoria escrita na mensagem -> categoria do catalogo KW.
CATEGORIA_SINONIMOS = {
    "Áudio": ("audio", "fones", "fone de ouvido", "headset", "caixas de som"),
    "Calçados": ("calcados", "tenis", "sneakers", "chuteiras"),
    "Beleza": ("beleza", "perfumes", "perfumaria", "skincare",
               "cuidados com a pele", "protetor solar", "cosmeticos"),
    "Academia": ("academia", "suplementos", "whey", "creatina", "fitness"),
    "Periféricos": ("perifericos", "mouses", "teclados", "gamer pc"),
    "Cozinha": ("cozinha", "air fryers", "eletrodomesticos de cozinha"),
    "Acessórios mobile": ("acessorios mobile", "power banks", "carregadores"),
    "Higiene pessoal": ("higiene pessoal", "cuidados capilares", "shampoo"),
    "Limpeza doméstica": ("limpeza domestica", "limpeza", "lavanderia"),
    "Utilidades": ("utilidades", "casa e cozinha", "organizacao"),
    "Smartphones": ("smartphones", "celulares", "telefones"),
    "Informática": ("informatica", "notebooks", "monitores", "computadores"),
    "Games": ("games", "consoles", "videogames", "jogos"),
    "Ferramentas": ("ferramentas",),
    "Automotivo": ("automotivo", "acessorios automotivos"),
    "Eletroportáteis": ("eletroportateis", "aspiradores", "cafeteiras",
                        "ventiladores"),
    "Smartwatches": ("smartwatches", "relogios inteligentes"),
    "Pets": ("pets", "pet shop", "racoes"),
    "Moda": ("moda", "roupas", "vestuario", "camisetas"),
    "Infantil": ("infantil", "brinquedos", "fraldas", "bebe"),
    "TVs": ("tvs", "televisores", "smart tvs"),
    "Eletrodomésticos grandes": ("eletrodomesticos", "geladeiras",
                                 "lavadoras", "linha branca"),
    "Climatização": ("climatizacao", "ar condicionado", "ar-condicionado"),
    "Casa inteligente": ("casa inteligente", "smart home"),
    "Móveis": ("moveis", "cadeiras", "colchoes"),
    "Mobilidade": ("mobilidade", "bicicletas", "bikes"),
    "Hardware gamer": ("hardware", "placas de video", "processadores"),
}
MARCAS_ESCOPO = (
    "Nike", "Adidas", "Asics", "Puma", "Olympikus", "Mizuno", "JBL", "QCY",
    "Edifier", "Soundcore", "Samsung", "Apple", "Motorola", "Xiaomi", "POCO",
    "LG", "Sony", "Logitech", "Razer", "HyperX", "Redragon", "Mondial",
    "Philco", "Britânia", "Tramontina", "Anker", "Baseus", "Ugreen",
    "Natura", "O Boticário", "CeraVe", "Principia", "Nivea", "Growth",
    "Soldiers", "Max Titanium", "Integralmedica", "Dove", "Pantene",
    "Stanley", "Bosch", "Makita", "DeWalt", "Amazfit", "Huawei", "Garmin",
    "Electrolux", "Brastemp", "Philips", "Arno", "Oster", "WAP",
)


def _norm(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _ascii_upper(value: str) -> str:
    return value.strip().upper().replace("Á", "A").replace("É", "E").replace("Í", "I").replace("Ó", "O").replace("Ú", "U").replace("Ã", "A").replace("Õ", "O").replace("Ç", "C")


def _valid_code(value: str) -> str | None:
    original = value.strip()
    code = _ascii_upper(value)
    if not CODE_RE.fullmatch(code) or code in BLACKLIST:
        return None
    if not original.isupper() and not any(ch.isdigit() for ch in original):
        return None
    if code.isdigit() or re.fullmatch(r"\d+[A-Z]?", code):
        return None
    if re.search(r"%|R\$|https?", code, re.I):
        return None
    return code if code.isupper() or any(ch.isdigit() for ch in code) else None


def _without_urls(text: str) -> str:
    return LINK_RE.sub(lambda match: " " * (match.end() - match.start()), text)


def _candidate_codes(text: str) -> list[tuple[str, int, int]]:
    without_urls = _without_urls(text)
    candidates: list[tuple[str, int, int]] = []
    for pattern in CODE_PATTERNS:
        for match in pattern.finditer(without_urls):
            code = _valid_code(match.group(1))
            if code:
                candidates.append((code, match.start(), match.end()))

    for match in UPPER_CODE_RE.finditer(without_urls):
        code = _valid_code(match.group(0))
        if code and code.startswith("CUPOM"):
            candidates.append((code, match.start(), match.end()))

    found: list[tuple[str, int, int]] = []
    seen = set()
    for code, start, end in sorted(candidates, key=lambda item: item[1]):
        if code not in seen:
            seen.add(code)
            found.append((code, start, end))
    return found


def _money(value: str) -> float | None:
    raw = re.sub(r"[^0-9.,]", "", value)
    if not raw:
        return None
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif "." in raw:
        whole, fraction = raw.rsplit(".", 1)
        if len(fraction) == 3 and whole.isdigit():
            raw = whole + fraction
        else:
            raw = whole + "." + fraction
    try:
        number = float(raw)
    except ValueError:
        return None
    return number if 0 <= number <= 10_000_000 else None


def _host(link: str) -> str:
    return (urlsplit(link.rstrip(".,;:!?)]}")).hostname or "").casefold()


def _store_do_host(host: str) -> str | None:
    if host in HOST_STORE:
        return HOST_STORE[host]
    for sufixo, loja in HOST_SUFFIX_STORE:
        if host == sufixo or host.endswith("." + sufixo):
            return loja
    return None


def _store(text: str) -> str | None:
    """Loja do cupom: dominio do link manda; depois a palavra de loja que
    aparece primeiro na mensagem. Link com dominio desconhecido e nenhuma
    loja citada = 'outra' (encurtador de terceiro, fora da esteira) --
    melhor ignorar do que cruzar cupom da Centauro com produto do ML.
    Sem link e sem loja citada = None (desconhecida, teste decide)."""
    links = LINK_RE.findall(text)
    for link in links:
        loja = _store_do_host(_host(link))
        if loja:
            return loja
    combined = _norm(text)
    melhor: tuple[int, str] | None = None
    for store, words in STORE_WORDS.items():
        for word in words:
            match = re.search(
                rf"(?<![a-z0-9]){re.escape(_norm(word))}(?![a-z0-9])", combined)
            if match and (melhor is None or match.start() < melhor[0]):
                melhor = (match.start(), store)
    if melhor:
        return melhor[1]
    return "outra" if links else None


def _produto_id(text: str) -> str | None:
    """ID do produto no link da mensagem (evidencia de pareamento, sem
    guardar o link de afiliado de terceiro)."""
    match = re.search(r"\b(MLB\d{6,})\b", text)
    if match:
        return match.group(1)
    match = re.search(r"/dp/([A-Z0-9]{10})\b", text)
    if match:
        return match.group(1)
    match = re.search(r"shopee\.com\.br/[^/\s]+-i\.(\d+)\.(\d+)", text)
    if match:
        return f"{match.group(1)}.{match.group(2)}"
    return None


def _titulo_produto(text: str) -> str | None:
    """Linha de titulo da oferta do grupo, para parear cupom de produto."""
    candidatas = []
    for linha in text.splitlines():
        limpa = LINK_RE.sub("", linha)
        limpa = re.sub(r"[^\w\sÀ-ÿ%.,/-]", " ", limpa)
        limpa = " ".join(limpa.split()).strip(" -·•|")
        baixo = _norm(limpa)
        if len(limpa) < 14 or len(limpa.split()) < 3:
            continue
        if any(termo in baixo for termo in (
                "cupom", "loja oficial", "r$", "off", "frete", "pix",
                "valido", "compra minima", "desconto max")):
            continue
        if limpa.endswith("?") or baixo.startswith(("ja viu", "corre", "olha")):
            continue
        candidatas.append(limpa)
    if not candidatas:
        return None
    return max(candidatas, key=len)[:140]


def _escopo(text: str) -> dict:
    """Escopo do cupom como escrito na mensagem, sem inventar.

    produto (pareado com titulo/ID da mesma mensagem) | categoria |
    marca | loja_oficial | selecionados | geral | desconhecido.
    """
    norm = _norm(text)
    base = {"escopo_tipo": "desconhecido", "escopo_valor": None,
            "produto_titulo": None, "produto_id": _produto_id(text)}

    match = re.search(r"loja oficial\s+(?:da\s+|do\s+|de\s+)?"
                      r"([A-Za-zÀ-ÿ][\wÀ-ÿ&.-]*(?:\s+[A-Za-zÀ-ÿ][\wÀ-ÿ&.-]*)?)",
                      text, re.I)
    if match and _norm(match.group(1)).strip() not in (
            "no", "na", "do mercado", "mercado livre"):
        valor = " ".join(match.group(1).split()).strip(" .,")
        # "Loja Oficial Principia no ML": corta o "no ML" do fim.
        valor = re.sub(r"\s+(?:no|na)\s+(?:ml|mercado livre|amazon|shopee)$",
                       "", valor, flags=re.I)
        if valor and _norm(valor) not in ("mercado livre", "ml"):
            # Loja oficial + oferta pareada continua produto: o titulo da
            # mesma mensagem manda no cruzamento.
            titulo = _titulo_produto(text)
            if titulo and re.search(r"R\$\s*[\d.,]+", text):
                return {**base, "escopo_tipo": "produto",
                        "escopo_valor": valor, "produto_titulo": titulo}
            return {**base, "escopo_tipo": "loja_oficial",
                    "escopo_valor": valor}

    # Categoria explicita: "em tenis", "categoria beleza", "so para audio",
    # "valido em eletronicos"... Exige preposicao de escopo antes do termo.
    for categoria, sinonimos in CATEGORIA_SINONIMOS.items():
        for sinonimo in sinonimos:
            if re.search(
                    r"\b(?:categoria|em|para|de|s[oó]\s+(?:em|para)|"
                    r"v[aá]lid[oa]\s+(?:em|para)|exclusiv[oa]\s+para)\s+"
                    + re.escape(sinonimo) + r"\b", norm):
                return {**base, "escopo_tipo": "categoria",
                        "escopo_valor": categoria}

    for marca in MARCAS_ESCOPO:
        if re.search(
                r"\b(?:marca|produtos?\s+(?:da\s+|de\s+)?|s[oó]\s+(?:em\s+|para\s+)?|"
                r"exclusiv[oa]\s+para(?:\s+produtos?)?\s+(?:da\s+|de\s+)?)"
                + re.escape(_norm(marca)) + r"\b", norm):
            return {**base, "escopo_tipo": "marca", "escopo_valor": marca}

    titulo = _titulo_produto(text)
    if titulo and re.search(r"R\$\s*[\d.,]+", text) and LINK_RE.search(text):
        return {**base, "escopo_tipo": "produto", "produto_titulo": titulo}

    if re.search(r"\bprodutos?\s+selecionados?\b|\bitens\s+selecionados?\b"
                 r"|\bselecionados?\s+para\s+voce\b", norm):
        return {**base, "escopo_tipo": "selecionados"}
    if re.search(r"\btodo\s+o\s+site\b|\bem\s+todo\s+o\s+site\b"
                 r"|\bqualquer\s+produto\b|\bcupom\s+geral\b"
                 r"|\bprodutos?\s+elegiveis\b", norm):
        return {**base, "escopo_tipo": "geral"}
    return base


def _validity_text(text: str) -> str | None:
    match = re.search(
        r"\b(?:"
        r"(?:v[aá]lid[oa]s?|validade|vence(?:m)?|expira(?:m)?|termina|acaba)"
        r"\s*(?:at[eé]|em|somente\s+em|somente\s+hoje|s[oó]\s+hoje)?\s*"
        r"(?:hoje|amanh[ãa]|\d{1,2}[./-]\d{1,2}(?:[./-]\d{2,4})?|"
        r"\d{4}-\d{2}-\d{2})"
        r"|(?:somente|s[oó]|apenas)\s+hoje"
        r"|termina\s+hoje"
        r")"
        r"(?:\s+(?:[àa]s)\s+\d{1,2}:\d{2})?"
        r"(?:,\s*enquanto\s+durarem\s+os\s+estoques)?",
        text,
        re.I,
    )
    return " ".join(match.group(0).split()).strip() if match else None


def _infer_year(day: int, month: int, captured_date: date) -> date | None:
    """Ano de '01.01' sem ano, com virada de ano e data recem-vencida.

    Cupom costuma valer dias/semanas, nao quase um ano. Aceita a
    ocorrencia entre 31 dias atras e 183 dias a frente da mensagem:
    21/12 + 01.01 -> 01/01 do ano seguinte; 21/12 + 20.12 -> ontem
    (ja vencido), nao dezembro do ano seguinte.
    """
    candidates: list[date] = []
    for year in (captured_date.year - 1, captured_date.year,
                 captured_date.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        delta = (candidate - captured_date).days
        if -31 <= delta <= 183:
            candidates.append(candidate)
    if candidates:
        return min(candidates,
                   key=lambda candidate: abs((candidate - captured_date).days))
    try:
        return date(captured_date.year, month, day)
    except ValueError:
        return None


def _validity_epoch(text: str | None, captured_at: float,
                    timestamp_was_explicit: bool = True) -> float | None:
    if not text:
        return None
    captured_date = datetime.fromtimestamp(captured_at, BRAZIL_TZ).date()
    iso_match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    date_match = re.search(
        r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?\b", text)
    time_match = re.search(r"\b(?:[àa]s)\s+(\d{1,2}):(\d{2})\b", text, re.I)
    try:
        if iso_match:
            year, month, day = map(int, iso_match.groups())
            target = date(year, month, day)
        elif date_match:
            day, month = int(date_match.group(1)), int(date_match.group(2))
            if date_match.group(3):
                year = int(date_match.group(3))
                if year < 100:
                    year += 2000
                target = date(year, month, day)
            else:
                target = _infer_year(day, month, captured_date)
                if target is None:
                    return None
        elif re.search(r"\bhoje\b", text, re.I):
            target = captured_date
        elif re.search(r"\bamanh[ãa]\b", text, re.I):
            target = captured_date + timedelta(days=1)
        else:
            return None
    except ValueError:
        return None
    if time_match:
        hour, minute = map(int, time_match.groups())
        try:
            exact_time = time(hour, minute, 0)
        except ValueError:
            return None
    else:
        exact_time = time(23, 59, 59)
    return datetime.combine(target, exact_time, BRAZIL_TZ).timestamp()

def _coupon_fields(text: str, captured_at: float, timestamp_was_explicit: bool) -> dict:
    percent_match = re.search(r"\b(\d{1,2}(?:[.,]\d{1,2})?)\s*%\s*(?:OFF\b)?", text, re.I)
    percent = None
    if percent_match:
        try:
            value = float(percent_match.group(1).replace(",", "."))
            if 0 < value <= 100:
                percent = value
        except ValueError:
            pass

    fixed_value = None
    if percent is None:
        match = re.search(r"\bR\$\s*([\d.,]+)\s*OFF\b", text, re.I)
        if match:
            fixed_value = _money(match.group(1))

    minimum = None
    if re.search(r"\bsem\s+compra\s+m[ií]nima\b", text, re.I):
        minimum = 0.0
    else:
        match = re.search(
            r"\b(?:compra\s*m[ií]n(?:ima)?\.?|m[ií]nimo|"
            r"(?:em\s+)?compras?\s+acima\s+de|acima\s+de)\s*:?\s*"
            r"(?:de\s*)?(?:R\$\s*)?([\d.,]+)",
            text,
            re.I,
        )
        if match:
            minimum = _money(match.group(1))

    maximum = None
    match = re.search(
        r"(?:desconto\s*m[aá]x(?:imo)?\.?|limite(?:\s+de\s+desconto)?|"
        r"teto(?:\s+de\s+desconto)?)\s*:?\s*(?:de\s*)?R\$\s*([\d.,]+)",
        text,
        re.I,
    )
    if match:
        maximum = _money(match.group(1))

    validity_text = _validity_text(text)
    # Link da mensagem e de afiliado de terceiro: NUNCA guardar como
    # link utilizavel. Serve so para detectar loja/produto_id/escopo;
    # o post sempre usa o link gerado pelo proprio sistema.
    return {
        "percentual": percent,
        "valor": fixed_value,
        "compra_minima": minimum,
        "desconto_maximo": maximum,
        "validade_texto": validity_text,
        "validade": _validity_epoch(validity_text, captured_at, timestamp_was_explicit),
        "link": "",
        "escopo_tipo": "desconhecido",
        "escopo_valor": None,
        "produto_titulo": None,
        "produto_id": None,
    }

def _canonical_source(source: str) -> str:
    value = str(source).strip()
    value = LINK_RE.sub("", value)
    value = re.sub(r"\b\d{7,}\b", "", value)
    value = re.sub(r"[A-Za-z0-9._+-]+@(?:g\.us|s\.whatsapp\.net|newsletter)\b", "", value, flags=re.I)
    value = re.sub(r"[;|\r\n]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" -·•")
    return value[:80] or "desconhecida"


def _connect(db_path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(db_path), timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 15000")
    connection.execute(
        """CREATE TABLE IF NOT EXISTS cupons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo TEXT NOT NULL UNIQUE,
            percentual REAL,
            valor REAL,
            compra_minima REAL,
            desconto_maximo REAL,
            validade REAL,
            validade_texto TEXT,
            fonte TEXT NOT NULL DEFAULT '',
            link TEXT NOT NULL DEFAULT '',
            loja TEXT,
            capturado_em REAL NOT NULL,
            ultimo_visto_em REAL,
            expirado_em REAL,
            ativo INTEGER NOT NULL DEFAULT 1
        )"""
    )
    columns = {row[1] for row in connection.execute("PRAGMA table_info(cupons)")}
    for name, sql_type in (("validade_texto", "TEXT"), ("loja", "TEXT"), ("expirado_em", "REAL"),
                           ("ativo", "INTEGER NOT NULL DEFAULT 1"),
                           ("esgotado", "INTEGER NOT NULL DEFAULT 0"),
                           ("testado_em", "REAL"),
                           ("teste_resultado", "TEXT NOT NULL DEFAULT ''"),
                           ("teste_desconto", "REAL"),
                           ("ultimo_visto_em", "REAL"),
                           ("escopo_tipo", "TEXT NOT NULL DEFAULT 'desconhecido'"),
                           ("escopo_valor", "TEXT"),
                           ("produto_titulo", "TEXT"),
                           ("produto_id", "TEXT")):
        if name not in columns:
            connection.execute(f"ALTER TABLE cupons ADD COLUMN {name} {sql_type}")
    connection.execute(
        "UPDATE cupons SET ultimo_visto_em = capturado_em "
        "WHERE ultimo_visto_em IS NULL")
    # Reclassifica linhas antigas pelo dominio do link capturado
    # (ex.: NIKE15 com tidd.ly = Centauro) antes de neutralizar.
    connection.execute(
        "UPDATE cupons SET loja = CASE"
        " WHEN link LIKE '%tidd.ly%' OR link LIKE '%centauro%' THEN 'centauro'"
        " WHEN link LIKE '%meli.la%' OR link LIKE '%mercadolivre%' THEN 'mercadolivre'"
        " WHEN link LIKE '%amzn.to%' OR link LIKE '%amazon%' THEN 'amazon'"
        " WHEN link LIKE '%shope.ee%' OR link LIKE '%shopee%' THEN 'shopee'"
        " WHEN link LIKE '%netshoes%' THEN 'netshoes'"
        " WHEN link LIKE '%magazineluiza%' OR link LIKE '%magalu%' THEN 'magalu'"
        " WHEN link LIKE '%kabum%' THEN 'kabum'"
        " WHEN link LIKE '%aliexpress%' THEN 'aliexpress'"
        " WHEN link LIKE '%shein%' THEN 'shein'"
        " ELSE 'outra' END"
        " WHERE link <> '' AND (loja IS NULL OR loja = '')")
    # Limpeza segura: link capturado era de afiliado de terceiro.
    connection.execute("UPDATE cupons SET link = '' WHERE link <> ''")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_cupons_active ON cupons(ativo, expirado_em, validade)")
    return connection


def _merge_sources(old: str, new: str) -> str:
    values = list(dict.fromkeys([part for part in old.split(" | ") if part] + [new]))
    return " | ".join(values)


def _upsert(connection: sqlite3.Connection, code: str, fields: dict, source: str,
            store: str | None, captured_at: float) -> bool:
    old = connection.execute("SELECT * FROM cupons WHERE codigo = ?", (code,)).fetchone()
    if old is None:
        connection.execute(
            """INSERT INTO cupons
               (codigo, percentual, valor, compra_minima, desconto_maximo,
                validade, validade_texto, link, fonte, loja, capturado_em,
                ultimo_visto_em, expirado_em, ativo, esgotado,
                escopo_tipo, escopo_valor, produto_titulo, produto_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, NULL, 1, 0,
                       ?, ?, ?, ?)""",
            (code, fields["percentual"], fields.get("valor"),
             fields["compra_minima"], fields["desconto_maximo"],
             fields["validade"], fields["validade_texto"],
             source, store, captured_at, captured_at,
             fields.get("escopo_tipo") or "desconhecido",
             fields.get("escopo_valor"), fields.get("produto_titulo"),
             fields.get("produto_id")),
        )
        return True

    sources = _merge_sources(old["fonte"], source)
    ultimo_visto = old["ultimo_visto_em"] or old["capturado_em"]
    # Historico antigo nao renova TTL nem ressuscita cupom esgotado depois.
    if captured_at < ultimo_visto:
        connection.execute(
            "UPDATE cupons SET fonte = ?, capturado_em = MIN(capturado_em, ?) "
            "WHERE codigo = ?", (sources, captured_at, code))
        return False
    if old["expirado_em"] is not None and captured_at <= old["expirado_em"]:
        connection.execute(
            "UPDATE cupons SET fonte = ?, ultimo_visto_em = MAX(ultimo_visto_em, ?) "
            "WHERE codigo = ?", (sources, captured_at, code))
        return False

    values = {
        name: fields.get(name) if fields.get(name) is not None else old[name]
        for name in ("percentual", "valor", "compra_minima",
                     "desconto_maximo", "validade", "validade_texto",
                     "escopo_valor", "produto_titulo", "produto_id")
    }
    # Escopo conhecido novo substitui desconhecido; desconhecido nao
    # apaga escopo ja conhecido.
    escopo_tipo = fields.get("escopo_tipo") or "desconhecido"
    if escopo_tipo == "desconhecido" and old["escopo_tipo"]:
        escopo_tipo = old["escopo_tipo"]
    # Mensagem nova sem validade nao apaga validade explicita ja conhecida.
    # Link sempre neutralizado: era de afiliado de terceiro.
    connection.execute(
        """UPDATE cupons SET percentual = ?, valor = ?, compra_minima = ?,
           desconto_maximo = ?, validade = ?, validade_texto = ?, link = '',
           fonte = ?, loja = ?, ultimo_visto_em = ?,
           escopo_tipo = ?, escopo_valor = ?, produto_titulo = ?,
           produto_id = ?,
           expirado_em = NULL, ativo = 1, esgotado = 0
           WHERE codigo = ?""",
        (values["percentual"], values["valor"], values["compra_minima"],
         values["desconto_maximo"], values["validade"],
         values["validade_texto"], sources,
         store or old["loja"], captured_at,
         escopo_tipo, values["escopo_valor"], values["produto_titulo"],
         values["produto_id"], code),
    )
    return False

def _positive_expiry_event(text: str) -> bool:
    for match in EXPIRED_RE.finditer(text):
        prefix = text[max(0, match.start() - 24):match.start()]
        if not re.search(r"\b(?:n[a?]o|nunca|ainda\s+n[a?]o)\s*$", prefix, re.I):
            return True
    return False


def ingest_message(db_path: str | Path, text: str, source: str,
                   captured_at: float | datetime | None = None) -> dict:
    """Parse and store coupon facts from one message, returning no raw text."""
    if not isinstance(text, str) or not text.strip():
        return {"capturados": 0, "novos": 0, "atualizados": 0, "expirados": 0,
                "codigos": [], "ignorados": [], "loja": None}
    timestamp_was_explicit = captured_at is not None
    if isinstance(captured_at, datetime):
        moment = captured_at if captured_at.tzinfo else captured_at.replace(tzinfo=BRAZIL_TZ)
        captured_epoch = moment.timestamp()
    elif captured_at is None:
        captured_epoch = clock.time()
    else:
        captured_epoch = float(captured_at)

    source_name = _canonical_source(source)
    store = _store(text)
    candidates = _candidate_codes(text)
    expiry_event = _positive_expiry_event(text) and bool(store) and bool(COUPON_WORD_RE.search(text))
    entries: list[tuple[str, dict]] = []
    validity_text = _validity_text(text)
    # So compartilha quando a validade vem depois do ultimo codigo
    # ("X ou Y, valido ate..."); canal oficial traz regra por cupom.
    validity_match = re.search(re.escape(validity_text), text, re.I) if validity_text else None
    shared_validity = bool(
        len(candidates) > 1 and validity_text and validity_match
        and validity_match.start() >= candidates[-1][1])

    escopo = _escopo(text)
    for index, (code, start, _end) in enumerate(candidates):
        segment = text if len(candidates) == 1 else text[start:(candidates[index + 1][1] if index + 1 < len(candidates) else len(text))]
        fields = _coupon_fields(segment, captured_epoch, timestamp_was_explicit)
        # Escopo vem da mensagem inteira (titulo/preco/loja ficam antes
        # do codigo nas ofertas de grupo).
        fields.update(escopo)
        if shared_validity and fields["validade"] is None:
            fields["validade_texto"] = validity_text
            fields["validade"] = _validity_epoch(validity_text, captured_epoch, timestamp_was_explicit)
        regra = {k: v for k, v in fields.items()
                 if k not in ("link", "escopo_tipo", "escopo_valor",
                              "produto_titulo", "produto_id")}
        if not expiry_event or any(value is not None for value in regra.values()):
            entries.append((code, fields))

    new_count = updated_count = expired_count = 0
    codes: list[str] = []
    connection = _connect(db_path)
    try:
        with connection:
            for code, fields in entries:
                if code not in codes:
                    codes.append(code)
                if _upsert(connection, code, fields, source_name, store, captured_epoch):
                    new_count += 1
                else:
                    updated_count += 1

            if expiry_event:
                if candidates:
                    for code, _, _ in candidates:
                        cursor = connection.execute(
                            "UPDATE cupons SET expirado_em = COALESCE(expirado_em, ?), "
                            "esgotado = 1, ativo = 0 "
                            "WHERE codigo = ? AND loja = ? "
                            "AND COALESCE(ultimo_visto_em, capturado_em) <= ? "
                            "AND (validade IS NULL OR validade > ?)",
                            (captured_epoch, code, store, captured_epoch, captured_epoch),
                        )
                        expired_count += cursor.rowcount
                else:
                    recent = connection.execute(
                        """SELECT codigo FROM cupons WHERE loja = ? AND expirado_em IS NULL
                           AND COALESCE(ultimo_visto_em, capturado_em) >= ?
                           AND COALESCE(ultimo_visto_em, capturado_em) <= ?
                           AND (validade IS NULL OR validade > ?)
                           ORDER BY COALESCE(ultimo_visto_em, capturado_em) DESC LIMIT 1""",
                        (store, captured_epoch - 6 * 3600, captured_epoch, captured_epoch),
                    ).fetchone()
                    if recent:
                        cursor = connection.execute(
                            "UPDATE cupons SET expirado_em = ?, esgotado = 1, ativo = 0 "
                            "WHERE codigo = ? AND expirado_em IS NULL",
                            (captured_epoch, recent["codigo"]),
                        )
                        expired_count += cursor.rowcount
                        if recent["codigo"] not in codes:
                            codes.append(recent["codigo"])

    finally:
        connection.close()

    utilizavel = store is None or store in LOJAS_ESTEIRA
    return {
        "capturados": len(entries) if utilizavel else 0,
        "novos": new_count if utilizavel else 0,
        "atualizados": updated_count if utilizavel else 0,
        "expirados": expired_count,
        "codigos": codes if utilizavel else [],
        # Outra loja: registrado para visibilidade, fora do cruzamento.
        "ignorados": [] if utilizavel else codes,
        "loja": store,
    }


def _listar(db_path, agora, ttl_horas, utilizaveis: bool) -> list[dict]:
    now = clock.time() if agora is None else agora
    ttl = sem_validade_horas() if ttl_horas is None else ttl_horas
    filtro_loja = ("(loja IS NULL OR loja IN ('mercadolivre','amazon','shopee'))"
                   if utilizaveis else
                   "(loja IS NOT NULL AND loja NOT IN "
                   "('mercadolivre','amazon','shopee'))")
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            f"""SELECT codigo, percentual, valor, compra_minima, desconto_maximo,
                      validade, validade_texto, link, fonte, loja, capturado_em,
                      ultimo_visto_em, escopo_tipo, escopo_valor,
                      produto_titulo, produto_id
               FROM cupons
               WHERE ativo = 1 AND COALESCE(esgotado, 0) = 0
                 AND expirado_em IS NULL AND {filtro_loja}
                 AND ((validade IS NOT NULL AND validade > ?)
                      OR (validade IS NULL AND
                          COALESCE(ultimo_visto_em, capturado_em) + ? > ?))
               ORDER BY COALESCE(ultimo_visto_em, capturado_em) DESC, codigo""",
            (now, ttl * 3600, now),
        ).fetchall()
    finally:
        connection.close()
    result = []
    for row in rows:
        item = dict(row)
        item["link"] = ""  # link de terceiro nunca sai daqui
        item["expira_em"] = (item["validade"] if item["validade"] is not None
                             else (item["ultimo_visto_em"] or item["capturado_em"])
                             + ttl * 3600)
        item["validade_informada"] = item["validade"] is not None
        result.append(item)
    return result


def list_active(db_path: str | Path, agora: float | None = None,
                ttl_horas: float | None = None) -> list[dict]:
    """Ativos utilizaveis (ML/Amazon/Shopee ou loja desconhecida)."""
    return _listar(db_path, agora, ttl_horas, utilizaveis=True)


def list_ignored(db_path: str | Path, agora: float | None = None,
                 ttl_horas: float | None = None) -> list[dict]:
    """Cupons de outra loja: visiveis, fora do cruzamento."""
    return _listar(db_path, agora, ttl_horas, utilizaveis=False)

def deactivate(db_path: str | Path, codigo: str) -> bool:
    """Mark one code inactive without deleting its historical row."""
    connection = _connect(db_path)
    try:
        with connection:
            cursor = connection.execute("UPDATE cupons SET ativo = 0 WHERE codigo = ?", (_ascii_upper(codigo),))
            return cursor.rowcount > 0
    finally:
        connection.close()
