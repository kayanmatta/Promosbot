"""Ofertas dos grupos monitorados: parser da mensagem + resolucao do link.

Os grupos de promocoes tem curadoria humana e diversidade que a busca
propria (hub/abas/catalogo) nao alcanca: foto, chamada, titulo,
"De R$ X por R$ Y no Pix/em Nx", loja oficial e link curto. Esta e a
fonte principal da esteira; a busca propria vira complemento.

Regras que nao mudam:
- Link da mensagem e de afiliado de TERCEIRO: nunca guardado como
  utilizavel nem postado. Ele so e resolvido (redirect) para IDENTIFICAR
  o produto; a fila guarda a URL canonica do produto, sem parametros de
  afiliado, e o post usa o link gerado pelo sistema (gerador oficial
  ML / tag Amazon).
- Loja fora de ML/Amazon/Shopee (Centauro, Netshoes...) nao entra.
- Preco anunciado no grupo nao e prova: revalidacao na pagina antes de
  postar continua obrigatoria (kw_auto.preparar).
"""
from __future__ import annotations

import ipaddress
import re
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

LINK_RE = re.compile(r"https?://[^\s<>\"'`]+", re.I)
LOJAS_ESTEIRA = ("mercadolivre", "amazon", "shopee")

# Dominio -> loja. Encurtadores usados nos grupos entram aqui.
HOST_LOJA = {
    "meli.la": "mercadolivre",
    "link.amazon": "amazon",
    "amzn.to": "amazon",
    "amzn.eu": "amazon",
    "shope.ee": "shopee",
    "s.shopee.com.br": "shopee",
    "tidd.ly": "centauro",
}
SUFIXO_LOJA = (
    ("mercadolivre.com.br", "mercadolivre"),
    ("mercadolivre.com", "mercadolivre"),
    ("amazon.com.br", "amazon"), ("amazon.com", "amazon"),
    ("shopee.com.br", "shopee"),
    ("centauro.com.br", "centauro"),
    ("netshoes.com.br", "netshoes"),
    ("magazineluiza.com.br", "magalu"), ("magalu.com", "magalu"),
    ("casasbahia.com.br", "casasbahia"),
    ("pontofrio.com.br", "pontofrio"),
    ("americanas.com.br", "americanas"),
    ("kabum.com.br", "kabum"),
    ("pichau.com.br", "pichau"),
    ("terabyteshop.com.br", "terabyteshop"),
    ("shein.com", "shein"),
    ("aliexpress.com", "aliexpress"),
    ("nike.com.br", "nike"),
    ("adidas.com.br", "adidas"),
    ("lojasrenner.com.br", "renner"),
    ("riachuelo.com.br", "riachuelo"),
    ("dafiti.com.br", "dafiti"),
    ("zattini.com.br", "zattini"),
)


def _norm(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", (texto or "").casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def loja_do_host(host: str) -> str | None:
    host = (host or "").casefold().rstrip(".")
    if host in HOST_LOJA:
        return HOST_LOJA[host]
    for sufixo, loja in SUFIXO_LOJA:
        if host == sufixo or host.endswith("." + sufixo):
            return loja
    return None


def loja_do_link(link: str) -> str | None:
    return loja_do_host(urlsplit(link).hostname or "")


def _dinheiro(texto: str) -> float | None:
    """'1.299,90' / '359' / '29,90' -> float. None se nao for preco."""
    limpo = (texto or "").strip().replace(".", "").replace(",", ".")
    try:
        valor = float(limpo)
    except ValueError:
        return None
    return valor if 0 < valor <= 1_000_000 else None


_PRECO = r"R\$\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{2})?|[0-9]+(?:,[0-9]{2})?)"
_DE_POR_RE = re.compile(
    r"\bde\s*:?\s*" + _PRECO + r"\s*(?:por|para|->|→)\s*:?\s*" + _PRECO, re.I)
_POR_RE = re.compile(
    r"\b(?:por|apenas|s[oó])\s*:?\s*" + _PRECO, re.I)
_QUALQUER_PRECO_RE = re.compile(_PRECO, re.I)
_PARCELA_RE = re.compile(
    r"\bem\s+(?:at[eé]\s+)?(\d{1,2})x\b(?:\s+sem\s+juros)?"
    r"|\b(\d{1,2})x\s+sem\s+juros\b", re.I)
_CUPOM_LINHA_RE = re.compile(r"\bcupom\b|\bc[oó]digo\b", re.I)
_LOJA_LINHA_RE = re.compile(
    r"loja oficial|vendido por|entregue por|frete gr[aá]tis", re.I)


@dataclass
class OfertaGrupo:
    titulo: str
    chamada: str | None
    preco: float
    preco_antigo: float | None
    loja: str | None  # pelo dominio do link; None = encurtador desconhecido
    link_terceiro: str  # so para resolver/identificar; nunca guardar/postar
    parcelamento: str | None = None
    cupom: str | None = None  # pareado, da mesma mensagem
    loja_oficial: bool = False

    @property
    def desconto(self) -> float:
        if not self.preco_antigo or self.preco_antigo <= self.preco:
            return 0.0
        return (1 - self.preco / self.preco_antigo) * 100


def _limpar_linha(linha: str) -> str:
    linha = linha.strip().strip("*_~` ").strip()
    return " ".join(linha.split())


def _eh_chamada(linha: str) -> bool:
    """Chamada dos grupos: curta, gritada (maiusculas) ou com emoji."""
    letras = [c for c in linha if c.isalpha()]
    if not letras or len(linha) > 60:
        return False
    maiusculas = sum(1 for c in letras if c.isupper()) / len(letras)
    return maiusculas >= 0.7


def parse_oferta_grupo(texto: str) -> OfertaGrupo | None:
    """Mensagem de grupo -> oferta, ou None se nao for oferta com link+preco.

    Formato dos grupos: [foto] chamada / titulo / De R$ X por R$ Y
    (no Pix | em Nx) / [loja oficial] / link. Variacoes aceitas: sem
    chamada, preco so com "por R$ Y", cupom pareado na mensagem.
    """
    if not texto or not isinstance(texto, str):
        return None
    links = [l.rstrip(".,;:!?)]}\"'") for l in LINK_RE.findall(texto)]
    if not links:
        return None
    # Link do produto: primeiro da esteira; senao primeiro de loja
    # conhecida (Centauro etc. -> ignorada registrada); senao o primeiro
    # (encurtador desconhecido, quem decide e a resolucao).
    link = next((l for l in links if loja_do_link(l) in LOJAS_ESTEIRA), None) \
        or next((l for l in links if loja_do_link(l)), None) \
        or links[0]
    loja = loja_do_link(link)

    sem_links = LINK_RE.sub(" ", texto)
    preco = preco_antigo = None
    m = _DE_POR_RE.search(sem_links)
    if m:
        preco_antigo, preco = _dinheiro(m.group(1)), _dinheiro(m.group(2))
        if preco_antigo is not None and preco is not None \
                and preco_antigo <= preco:
            preco_antigo = None
    if preco is None:
        m = _POR_RE.search(sem_links)
        if m:
            preco = _dinheiro(m.group(1))
    if preco is None:
        precos = [v for v in (_dinheiro(g) for g in
                              _QUALQUER_PRECO_RE.findall(sem_links)) if v]
        # Um preco so, sem "de/por": entra sem desconto comprovado e a
        # regra de desconto minimo decide (nao inventa preco antigo).
        if len(precos) == 1:
            preco = precos[0]
        elif len(precos) >= 2:
            # Dois precos sem de/por: maior e o antigo, menor o atual.
            preco_antigo, preco = max(precos), min(precos)
            if preco_antigo <= preco:
                preco_antigo = None
    if not preco:
        return None

    parcelamento = None
    mp = _PARCELA_RE.search(sem_links)
    if mp:
        vezes = mp.group(1) or mp.group(2)
        parcelamento = f"em até {vezes}x" if "sem juros" in _norm(mp.group(0)) \
            else f"em {vezes}x"
        if "sem juros" in _norm(mp.group(0)):
            parcelamento += " sem juros"
    elif re.search(r"\bno pix\b|\bvia pix\b", sem_links, re.I):
        parcelamento = "preço no Pix"

    # Titulo/chamada: linhas antes do preco, sem link/cupom/loja/preco.
    candidatas = []
    for linha in texto.splitlines():
        limpa = _limpar_linha(LINK_RE.sub(" ", linha))
        if not limpa or len(limpa) < 3:
            continue
        if _QUALQUER_PRECO_RE.search(limpa) and len(limpa) < 45:
            continue  # linha do preco
        if _CUPOM_LINHA_RE.search(limpa):
            continue
        if _LOJA_LINHA_RE.search(limpa) and len(limpa) < 60:
            continue
        candidatas.append(limpa)
    if not candidatas:
        return None
    chamada = None
    if len(candidatas) >= 2 and _eh_chamada(candidatas[0]):
        chamada, titulo = candidatas[0], candidatas[1]
    else:
        titulo = max(candidatas, key=len) if len(candidatas) > 1 \
            else candidatas[0]
        if len(candidatas) >= 2 and candidatas[0] != titulo \
                and len(candidatas[0]) <= 60:
            chamada = candidatas[0]
    titulo = _QUALQUER_PRECO_RE.sub("", titulo).strip(" -–—|")
    if len(titulo) < 5:
        return None

    cupom = None
    try:
        import kw_cupons
        pareados = kw_cupons.parse_cupons(texto)
        # Cupom pareado so vale se for da mesma loja (ou loja nao citada);
        # cupom de outra loja na mesma mensagem nao pareia.
        for c in pareados:
            if not c.loja or not loja or c.loja == loja:
                cupom = c.codigo
                break
    except Exception:
        cupom = None

    return OfertaGrupo(
        titulo=titulo[:200], chamada=(chamada or None),
        preco=preco, preco_antigo=preco_antigo, loja=loja,
        link_terceiro=link, parcelamento=parcelamento, cupom=cupom,
        loja_oficial=bool(re.search(r"loja oficial", texto, re.I)),
    )


def canonizar_url(url: str) -> tuple[str, str, str] | None:
    """URL final do redirect -> (loja, url_canonica_sem_afiliado, kind).

    Sem query string: matt_word/matt_tool/tag de terceiro morrem aqui.
    None quando nao da para identificar produto da esteira.
    """
    partes = urlsplit(url or "")
    host = (partes.hostname or "").casefold()
    loja = loja_do_host(host)
    caminho = partes.path or ""
    if loja == "mercadolivre":
        m = re.search(r"/p/(MLB\d{6,})", caminho)
        if m:
            return loja, f"https://www.mercadolivre.com.br/p/{m.group(1)}", "catalog"
        m = re.search(r"(MLB-\d{6,})", caminho)
        if m:
            return (loja,
                    f"https://produto.mercadolivre.com.br/{m.group(1)}-_JM",
                    "item")
        m = re.search(r"/up/(MLBU\d{6,})", caminho)
        if m:
            return loja, f"https://www.mercadolivre.com.br/up/{m.group(1)}", "catalog"
        # Pagina de anuncio com slug terminada em _JM, sem ID legivel:
        # caminho limpo, sem query (afiliado de terceiro fora). Slug
        # generico (categoria/loja/ofertas) NAO e produto: entrar na
        # fila so para o gerador recusar depois e o que travava a
        # oferta de grupo sem postar.
        if caminho.rstrip("/").endswith("_JM") and "/sec/" not in caminho:
            return loja, f"https://www.mercadolivre.com.br{caminho}", "item"
        return None
    if loja == "amazon":
        m = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})\b", caminho)
        if m:
            return loja, f"https://www.amazon.com.br/dp/{m.group(1)}", "item"
        return None
    if loja == "shopee":
        m = re.search(r"-i\.(\d+)\.(\d+)", caminho) or \
            re.search(r"/product/(\d+)/(\d+)", caminho)
        if m:
            return (loja,
                    f"https://shopee.com.br/product/{m.group(1)}/{m.group(2)}",
                    "item")
        return None
    return None


def _host_seguro(host: str) -> bool:
    """Redirect de grupo nao pode apontar para a rede local do operador."""
    host = (host or "").casefold().rstrip(".")
    if not host or host == "localhost" or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True  # nome publico; DNS nao e resolvido aqui
    return not (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast)


class _SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _meta_refresh(html: str) -> str | None:
    m = re.search(r'http-equiv=["\']refresh["\'][^>]*url=([^"\'> ]+)',
                  html or "", re.I)
    return m.group(1).strip() if m else None


def _url_produto_no_html(html: str):
    """URL canonica de produto escondida numa pagina de transicao."""
    for m in re.finditer(r'https?://[^\s"\'<>]+', html or ""):
        canonica = canonizar_url(m.group(0).replace("&amp;", "&"))
        if canonica:
            return canonica
    m = re.search(r'\b(MLB-?\d{6,})\b', html or "")
    if m:
        codigo = m.group(1).replace("-", "")
        return ("mercadolivre",
                f"https://www.mercadolivre.com.br/p/{codigo}", "catalog")
    return None


def resolver_link(link: str, timeout: float = 8.0,
                  max_saltos: int = 5) -> tuple[str, str, str] | None:
    """Segue o redirect do link curto so para identificar o produto.

    HEAD primeiro (sem baixar pagina); se o encurtador recusar HEAD,
    GET descartando o corpo. Nao usa cookies/sessao de ninguem e nao
    contorna nada: e o redirect publico do proprio link.
    """
    atual = link
    opener = urllib.request.build_opener(_SemRedirect)
    for _ in range(max_saltos + 1):
        partes = urlsplit(atual)
        if partes.scheme not in ("http", "https") \
                or not _host_seguro(partes.hostname or ""):
            return None
        canonica = canonizar_url(atual)
        if canonica and loja_do_link(atual) in LOJAS_ESTEIRA \
                and urlsplit(atual).hostname not in HOST_LOJA:
            return canonica  # ja e URL de produto, nao precisa seguir
        destino = None
        for metodo in ("HEAD", "GET"):
            pedido = urllib.request.Request(
                atual, method=metodo,
                headers={
                    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                                   "Chrome/131.0 Safari/537.36"),
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "pt-BR,pt;q=0.9"})
            try:
                with opener.open(pedido, timeout=timeout) as resposta:
                    destino = resposta.headers.get("Location")
                    if metodo == "GET" and not destino:
                        # Encurtador que responde 200 com pagina de
                        # transicao (meta refresh / link no HTML):
                        # procura a URL do produto no corpo.
                        corpo = resposta.read(262144).decode(
                            "utf-8", "ignore")
                        achado = _url_produto_no_html(corpo)
                        if achado:
                            return achado
                        destino = _meta_refresh(corpo)
            except urllib.error.HTTPError as exc:
                destino = exc.headers.get("Location") if exc.headers else None
                if destino:
                    break
                if metodo == "GET":
                    return canonizar_url(atual)
            except (urllib.error.URLError, OSError, ValueError):
                if metodo == "GET":
                    return None
            if destino:
                break
        if not destino:
            return canonizar_url(atual)
        atual = urllib.request.urljoin(atual, destino)
    return canonizar_url(atual)
