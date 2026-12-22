"""
Prazo de entrega lido do anuncio (Mercado Livre e Amazon).

So usa o que o texto do cartao/pagina mostra: "Chega antes do Natal",
"Chegara amanha", "Chega entre 22 e 23 de dezembro", "Entrega ate
24/12". "Frete gratis" nao e prazo e nao marca nada. Sem evidencia
de data, nao inventa: o filtro corta e o selo nao entra.

O prazo real depende do CEP de quem compra; por isso o selo da
mensagem avisa para conferir o CEP.

Adaptado do sistema do Wallaci (kwpromos/entrega.py) na integracao
2026-12-22. cfg pode ser dict ou objeto (AutoConfig).
"""
import re
import unicodedata
from datetime import date, timedelta

_MESES = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5,
    "junho": 6, "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10,
    "novembro": 11, "dezembro": 12,
    "jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
    "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
}
_MESES_RE = "|".join(sorted(_MESES, key=len, reverse=True))


def _sem_acento(texto: str) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _data(dia: int, mes: int, hoje: date) -> date | None:
    """Data no ano corrente; se ja passou ha muito, e do ano que vem
    (ex.: em dezembro, "chega 5 de janeiro" e janeiro do ano seguinte)."""
    try:
        d = date(hoje.year, mes, dia)
    except ValueError:
        return None
    if (hoje - d).days > 60:
        try:
            d = date(hoje.year + 1, mes, dia)
        except ValueError:
            return None
    return d


def parse_entrega(texto: str, hoje: date | None = None) -> dict:
    """Le o prazo do texto do anuncio.

    Devolve {"texto": trecho lido ou None, "ate": date|None,
    "antes_natal": bool}. "ate" e a data limite (a maior, quando o
    anuncio da um intervalo). Sem prazo legivel, tudo vazio/False.
    """
    hoje = hoje or date.today()
    t = " " + re.sub(r"\s+", " ", _sem_acento(texto)) + " "
    resultado = {"texto": None, "ate": None, "antes_natal": False,
                 "depois_natal": False, "generico_natal": False}

    def marcar(trecho, ate):
        resultado["texto"] = trecho.strip()
        resultado["ate"] = ate
        natal = date(hoje.year, 12, 24)
        resultado["antes_natal"] = bool(
            ate and ate <= natal and hoje <= natal)
        return resultado

    # Negativa explicita vence qualquer selo generico do cartao:
    # "Este produto sera entregue apos o Natal" (Amazon, 22/12/2026).
    m = re.search(r"(entregue|entrega|chega|chegara)[^.]{0,40}"
                  r"(apos|depois) do natal", t)
    if m:
        r = marcar(m.group(0), date(hoje.year, 12, 25))
        r["antes_natal"] = False
        r["depois_natal"] = True
        return r

    # "Chega antes do Natal" / "entrega ate o Natal": o proprio anuncio
    # promete; a data limite vira 24/12 do ano corrente.
    m = re.search(r"(chega|chegara|entrega|receba)[^.]{0,30}antes do natal", t)
    if m:
        r = marcar(m.group(0), date(hoje.year, 12, 24))
        r["antes_natal"] = hoje <= date(hoje.year, 12, 24)
        r["generico_natal"] = True
        return r

    # Intervalo: "chega entre 22 e 23 de dezembro", "entre 22/12 e 23/12".
    m = re.search(
        rf"(?:chega|chegara|entrega|receba)[^.]*?entre\s+(\d{{1,2}})"
        rf"(?:\s+de\s+({_MESES_RE}))?(?:/(\d{{1,2}}))?\s+e\s+(\d{{1,2}})"
        rf"(?:\s+de\s+({_MESES_RE}))?(?:/(\d{{1,2}}))?", t)
    if m:
        mes2 = (_MESES.get(m.group(5) or "") or
                (int(m.group(6)) if m.group(6) else None) or
                _MESES.get(m.group(2) or "") or
                (int(m.group(3)) if m.group(3) else None))
        if mes2 and 1 <= mes2 <= 12:
            ate = _data(int(m.group(4)), mes2, hoje)
            if ate:
                return marcar(m.group(0), ate)

    # Data unica: "chega 23 de dezembro", "entrega ate 24/12",
    # "receba ate segunda, 22 de dez".
    m = re.search(
        rf"(?:chega|chegara|entrega|receba|chegando)[^.]*?"
        rf"(?:ate\s+|dia\s+|em\s+)?(\d{{1,2}})\s*(?:de\s+({_MESES_RE})|/(\d{{1,2}}))",
        t)
    if m:
        mes = _MESES.get(m.group(2) or "") or (
            int(m.group(3)) if m.group(3) else None)
        if mes and 1 <= mes <= 12:
            ate = _data(int(m.group(1)), mes, hoje)
            if ate:
                return marcar(m.group(0), ate)

    # Relativo: hoje / amanha / depois de amanha.
    for padrao, dias in ((r"(?:chega|chegara|entrega|receba)[^.]{0,25}"
                          r"depois de amanha", 2),
                         (r"(?:chega|chegara|entrega|receba)[^.]{0,25}amanha", 1),
                         (r"(?:chega|chegara|entrega|receba)[^.]{0,25}hoje", 0)):
        m = re.search(padrao, t)
        if m:
            return marcar(m.group(0), hoje + timedelta(days=dias))

    # "em ate 3 dias" / "prazo de 2 dias uteis": conta corrido, sem
    # prometer dia util; so entra se o texto falar de entrega/chegada.
    m = re.search(r"(?:chega|chegara|entrega|prazo)[^.]{0,25}"
                  r"(?:em\s+)?(?:ate\s+)?(\d{1,2})\s+dias", t)
    if m:
        return marcar(m.group(0), hoje + timedelta(days=int(m.group(1))))

    return resultado


def aplicar_entrega(oferta, texto: str, hoje: date | None = None):
    """Preenche os campos de entrega da oferta a partir do texto."""
    info = parse_entrega(texto, hoje)
    oferta.entrega_texto = info["texto"]
    oferta.entrega_ate = info["ate"].isoformat() if info["ate"] else None
    oferta.chega_antes_natal = info["antes_natal"]
    return oferta



def _cfg_get(cfg, nome, padrao=None):
    if cfg is None:
        return padrao
    if isinstance(cfg, dict):
        return cfg.get(nome, padrao)
    return getattr(cfg, nome, padrao)

def data_limite_config(cfg: dict | None, hoje: date | None = None) -> date:
    """Data limite do filtro: campo do painel (AAAA-MM-DD ou DD/MM/AAAA)
    ou 24/12 do ano corrente, que e o padrao do Natal."""
    hoje = hoje or date.today()
    bruto = str(_cfg_get(cfg, "entrega_limite") or "").strip()
    for padrao, ordem in ((r"^(\d{4})-(\d{1,2})-(\d{1,2})$", (0, 1, 2)),
                          (r"^(\d{1,2})/(\d{1,2})/(\d{4})$", (2, 1, 0)),
                          (r"^(\d{1,2})/(\d{1,2})$", (None, 1, 0))):
        m = re.match(padrao, bruto)
        if not m:
            continue
        partes = [int(g) if g else None for g in m.groups()]
        ano = partes[ordem[0]] if ordem[0] is not None else hoje.year
        try:
            return date(ano, partes[ordem[1]], partes[ordem[2]])
        except ValueError:
            break
    return date(hoje.year, 12, 24)


def filtro_entrega_ativo(cfg: dict | None) -> bool:
    return bool(_cfg_get(cfg, "so_entrega_antes_limite"))


def passa_no_prazo(oferta, cfg: dict | None,
                   hoje: date | None = None) -> bool:
    """Com o filtro desligado, tudo passa. Ligado, so entra oferta com
    evidencia de entrega ate a data limite (sem prazo lido, corta)."""
    if not filtro_entrega_ativo(cfg):
        return True
    limite = data_limite_config(cfg, hoje)
    if getattr(oferta, "chega_antes_natal", False) and \
            limite >= date((hoje or date.today()).year, 12, 24):
        return True
    ate = getattr(oferta, "entrega_ate", None)
    if not ate:
        return False
    try:
        return date.fromisoformat(str(ate)[:10]) <= limite
    except ValueError:
        return False


def filtrar_por_prazo(ofertas, cfg: dict | None,
                      hoje: date | None = None):
    """(que_passam, quantas_cortadas) para busca/fila/status."""
    if not filtro_entrega_ativo(cfg):
        return list(ofertas), 0
    passam = [o for o in ofertas if passa_no_prazo(o, cfg, hoje)]
    return passam, len(ofertas) - len(passam)


def selo_entrega(oferta, cfg: dict | None = None,
                 hoje: date | None = None) -> str | None:
    """Linha do selo para a mensagem, so com evidencia no anuncio.
    Natal quando o anuncio promete antes do Natal ou a data lida e
    ate 24/12; outra data limite vira "chega ate DD/MM"."""
    hoje = hoje or date.today()
    natal = date(hoje.year, 12, 24)
    limite = data_limite_config(cfg, hoje)
    ate = None
    if getattr(oferta, "entrega_ate", None):
        try:
            ate = date.fromisoformat(str(oferta.entrega_ate)[:10])
        except ValueError:
            ate = None
    if getattr(oferta, "chega_antes_natal", False) or (ate and ate <= natal):
        if hoje <= natal:
            return "🎄 Chega antes do Natal (confira seu CEP)"
        return None
    if ate and filtro_entrega_ativo(cfg) and ate <= limite:
        return f"📦 Chega até {ate:%d/%m} (confira seu CEP)"
    return None


# Preset de campanha de Natal para o modo campanha: nome, filtro de
# entrega ligado ate 24/12 e avisos de cupom ligados. Nao liga a
# campanha sozinho; quem clica no painel decide.
def preset_natal(hoje: date | None = None) -> dict:
    hoje = hoje or date.today()
    return {
        "campanha_nome": "Natal",
        "campanha_avisos": True,
        "so_entrega_antes_limite": True,
        "entrega_limite": date(hoje.year, 12, 24).isoformat(),
    }
