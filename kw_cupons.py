"""Cupons KW Promos: tabela, parser de mensagem e cruzamento com a oferta.

Cupom e peca central da esteira (2026-12-21): a maioria das postagens dos
grupos de promocoes existe porque o cupom derruba o preco. Fontes: canais
oficiais, grupos indicados e o campo "colar cupom" da aba Cupons.

Travas anti-invencao (estilo pega-oferta): so vira cupom codigo de verdade
(maiusculas e/ou com numero, 4-24 caracteres). "Use o cupom abaixo",
"cupom exclusivo" e afins NAO viram codigo. Regra que a mensagem nao
trouxe fica vazia: nunca inventar percentual, minima, teto ou validade.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
import os
import re
import sqlite3
import time
from pathlib import Path

# Palavras que aparecem depois de "cupom" mas nao sao codigo.
_NAO_CODIGO = {
    "ABAIXO", "EXCLUSIVO", "EXCLUSIVA", "NOVO", "NOVOS", "DE", "DO", "DA",
    "NO", "NA", "PIX", "OFF", "DESCONTO", "PROMOCIONAL", "ESPECIAL",
    "MERCADO", "LIVRE", "AMAZON", "SHOPEE", "GRUPO", "LINK", "SITE", "APP",
    "HOJE", "AGORA", "AQUI", "ESSE", "ESTE", "ESSES", "TODOS", "GERAL",
}
_CODIGO_RE = r"[A-Z][A-Z0-9]{3,23}"
BRAZIL_TZ = timezone(timedelta(hours=-3))
CUPOM_SEM_VALIDADE_HORAS_PADRAO = 48.0
LOJAS_ESTEIRA = ("mercadolivre", "amazon", "shopee")


def _norm(texto: str | None) -> str:
    import unicodedata
    texto = unicodedata.normalize("NFKD", (texto or "").casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def _tokens(texto: str | None) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", _norm(texto))
            if len(t) >= 3}


def cupom_sem_validade_horas() -> float:
    """TTL configuravel (KW_CUPOM_SEM_VALIDADE_HORAS), padrao 48h."""
    try:
        horas = float(os.environ.get("KW_CUPOM_SEM_VALIDADE_HORAS", "48"))
    except (TypeError, ValueError):
        return CUPOM_SEM_VALIDADE_HORAS_PADRAO
    return horas if horas > 0 else CUPOM_SEM_VALIDADE_HORAS_PADRAO


@dataclass
class Cupom:
    codigo: str
    percentual: float | None = None
    valor: float | None = None  # desconto fixo em R$, quando nao e percentual
    compra_minima: float | None = None
    desconto_maximo: float | None = None
    validade: float | None = None  # epoch; fim do dia informado
    fonte: str = ""
    link: str = ""
    capturado_em: float = field(default_factory=time.time)
    ultimo_visto_em: float | None = None
    ativo: int = 1
    esgotado: int = 0  # aviso "cupom X esgotado" ou teste no carrinho falhou
    testado_em: float | None = None
    teste_resultado: str = ""  # pegou | nao_pegou | nao_testavel
    teste_desconto: float | None = None
    loja: str | None = None  # mercadolivre|amazon|shopee|outra loja|None
    # Escopo: produto|categoria|marca|loja_oficial|selecionados|geral|
    # desconhecido. Link capturado e de terceiro: nunca guardar/usar.
    escopo_tipo: str = "desconhecido"
    escopo_valor: str | None = None
    produto_titulo: str | None = None
    produto_id: str | None = None
    validade_texto: str | None = None
    expirado_em: float | None = None  # coluna do captador (kw_coupons)
    id: int | None = None

    def expira_em(self, ttl_horas: float | None = None) -> float:
        """Validade escrita; sem ela, ultima vez visto + TTL (48h)."""
        if self.validade is not None:
            return self.validade
        ttl = cupom_sem_validade_horas() if ttl_horas is None else ttl_horas
        return (self.ultimo_visto_em or self.capturado_em) + ttl * 3600

    def vigente(self, agora: float | None = None,
                ttl_horas: float | None = None) -> bool:
        agora = time.time() if agora is None else agora
        return (bool(self.ativo) and not self.esgotado
                and self.expirado_em is None
                and self.expira_em(ttl_horas) >= agora)

    def fator_prioridade(self, agora: float | None = None,
                         ttl_horas: float | None = None) -> float:
        """Perto de expirar perde prioridade, sem sair da disputa."""
        agora = time.time() if agora is None else agora
        restante_horas = (self.expira_em(ttl_horas) - agora) / 3600
        if restante_horas <= 6:
            return 0.70
        if restante_horas <= 24:
            return 0.85
        return 1.0

    def desconto_para(self, preco: float) -> float:
        """Desconto em R$ deste cupom num preco, respeitando minima e teto.

        0 quando nao compativel ou quando a regra nao permite calcular
        (codigo sem percentual/valor conhecido: anuncia o codigo, sem
        inventar preco final)."""
        if preco <= 0:
            return 0.0
        if self.compra_minima is not None and preco < self.compra_minima:
            return 0.0
        if self.percentual:
            desconto = preco * self.percentual / 100.0
        elif self.valor:
            desconto = self.valor
        else:
            return 0.0
        if self.desconto_maximo is not None:
            desconto = min(desconto, self.desconto_maximo)
        return round(min(desconto, preco), 2)

    @property
    def utilizavel(self) -> bool:
        """Fora da esteira (Centauro etc.) nunca cruza com oferta."""
        return self.loja is None or self.loja in LOJAS_ESTEIRA

    @property
    def escopo_conhecido(self) -> bool:
        return self.escopo_tipo in (
            "produto", "categoria", "marca", "loja_oficial", "geral")

    def escopo_compativel(self, titulo: str | None = None,
                          categoria: str | None = None,
                          url: str | None = None) -> bool:
        """Escopo escrito na mensagem manda no cruzamento.

        produto: mesmo ID ou titulo parecido com o da mensagem.
        categoria: categoria da oferta igual a do escopo.
        marca/loja_oficial: valor presente no titulo da oferta.
        geral: sempre. selecionados/desconhecido: candidato, mas quem
        decide e o teste no carrinho (ver aplicar_cupom)."""
        tipo = self.escopo_tipo or "desconhecido"
        if tipo in ("geral", "selecionados", "desconhecido"):
            return True
        if tipo == "produto":
            if self.produto_id and url and self.produto_id in url:
                return True
            if self.produto_titulo and titulo:
                a, b = _tokens(self.produto_titulo), _tokens(titulo)
                if a and b and len(a & b) / min(len(a), len(b)) >= 0.6:
                    return True
            # Loja oficial pareada: mesmo vendedor/marca no titulo tambem
            # pareia quando o titulo da mensagem veio cortado.
            return bool(self.escopo_valor and titulo
                        and _norm(self.escopo_valor) in _norm(titulo)
                        and self.produto_titulo
                        and len(_tokens(self.produto_titulo) & _tokens(titulo)) >= 2)
        if tipo == "categoria":
            return bool(categoria and self.escopo_valor
                        and _norm(categoria) == _norm(self.escopo_valor))
        if tipo in ("marca", "loja_oficial"):
            return bool(self.escopo_valor and titulo
                        and re.search(r"(?<![a-z0-9])"
                                      + re.escape(_norm(self.escopo_valor))
                                      + r"(?![a-z0-9])", _norm(titulo)))
        return True

    def compativel(self, preco: float, agora: float | None = None,
                   ttl_horas: float | None = None,
                   titulo: str | None = None,
                   categoria: str | None = None,
                   url: str | None = None,
                   loja: str | None = None) -> bool:
        if not self.vigente(agora, ttl_horas) or preco <= 0:
            return False
        if not self.utilizavel:
            return False
        if loja and self.loja and self.loja != loja:
            return False
        if self.compra_minima is not None and preco < self.compra_minima:
            return False
        # Sem contexto da oferta, escopo restrito nao pode ser afirmado:
        # so entra quando titulo/categoria/url foram informados e casam.
        if self.escopo_tipo in ("produto", "categoria", "marca",
                                "loja_oficial") \
                and titulo is None and categoria is None and url is None:
            return False
        return self.escopo_compativel(titulo, categoria, url)


def _reais_texto(texto: str | None) -> float | None:
    if not texto:
        return None
    limpo = texto.replace("R$", "").strip().replace(".", "").replace(",", ".")
    try:
        valor = float(re.search(r"[0-9]+(?:\.[0-9]{1,2})?", limpo).group())
    except (AttributeError, ValueError):
        return None
    return valor if valor > 0 else None


def _validade_epoch(dia: int, mes: int, ano: int | None,
                    agora: float | None = None) -> float | None:
    """'Valido ate 01.01' -> fim daquele dia, inferindo a virada do ano."""
    agora_dt = datetime.fromtimestamp(
        agora if agora is not None else time.time(), BRAZIL_TZ)
    if ano:
        anos = [ano]
    else:
        anos = [agora_dt.year - 1, agora_dt.year, agora_dt.year + 1]
    candidatos: list[date] = []
    for ano_tentativa in anos:
        try:
            candidato = date(ano_tentativa, mes, dia)
        except ValueError:
            continue
        if ano:
            candidatos.append(candidato)
        elif -31 <= (candidato - agora_dt.date()).days <= 183:
            candidatos.append(candidato)
    if not candidatos:
        try:
            candidatos = [date(agora_dt.year, mes, dia)]
        except ValueError:
            return None
    alvo = min(candidatos,
               key=lambda candidato: abs((candidato - agora_dt.date()).days))
    return datetime(alvo.year, alvo.month, alvo.day, 23, 59, 59,
                    tzinfo=BRAZIL_TZ).timestamp()

def _codigos_da_mensagem(texto: str) -> list[str]:
    """Codigos explicitos da mensagem, sem inventar.

    Formatos reais: "🎟️ PRECOSPECIALML 👉 25% OFF",
    "Use o Cupom: ICMELI", "Use o Cupom: MELITO ou ICMELI",
    "cupom: CUPOMNAHORA30".
    """
    codigos: list[str] = []

    def aceitar(codigo: str) -> None:
        codigo = codigo.strip().upper()
        if codigo in _NAO_CODIGO or len(codigo) < 4:
            return
        # Codigo de verdade: maiusculas com numero, ou palavra-codigo longa
        # toda em maiusculas no texto original (ICMELI, MELITO).
        if codigo not in codigos:
            codigos.append(codigo)

    # "Use o Cupom: X ou Y" / "cupom: X" (aceita dois codigos com "ou")
    for m in re.finditer(
            r"(?i)cupom\s*[:\-]\s*(" + _CODIGO_RE + r")"
            r"(?:\s+ou\s+(" + _CODIGO_RE + r"))?", texto):
        # So aceita se no texto original esta em maiusculas (nao e palavra comum)
        for grupo in (m.group(1), m.group(2)):
            if grupo and grupo == grupo.upper():
                aceitar(grupo)
    # "🎟️ CODIGO 👉 25% OFF" (canal oficial)
    for m in re.finditer(r"🎟️?\s*(" + _CODIGO_RE + r")\s*(?:👉|->|-|:)?\s*\d+\s*%\s*OFF",
                         texto):
        if m.group(1) == m.group(1).upper():
            aceitar(m.group(1))
    return codigos


def parse_esgotados(texto: str) -> list[str]:
    """Codigos avisados como esgotados: "❌ Cupom MELITD esgotado",
    "esgotou o cupom X", "cupom esgotado: X". Mesma trava anti-invencao:
    so codigo em maiusculas de verdade, nunca palavra comum."""
    if not texto:
        return []
    codigos: list[str] = []
    padroes = (
        r"(?i)cupom\s+(" + _CODIGO_RE + r")\s+esgotad[oa]",
        r"(?i)esgotou\s+(?:o\s+)?cupom\s*[:\-]?\s*(" + _CODIGO_RE + r")",
        r"(?i)cupom\s+esgotad[oa]\s*[:\-]\s*(" + _CODIGO_RE + r")",
        r"(?i)(" + _CODIGO_RE + r")\s+esgotad[oa]\b",
    )
    for padrao in padroes:
        for m in re.finditer(padrao, texto):
            codigo = m.group(1).strip().upper()
            if (m.group(1) == m.group(1).upper()
                    and codigo not in _NAO_CODIGO and len(codigo) >= 4
                    and codigo not in codigos):
                codigos.append(codigo)
    return codigos


def _regras_da_mensagem(texto: str, agora: float | None = None) -> dict:
    percentual = None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*%\s*OFF", texto, re.IGNORECASE)
    if m:
        percentual = float(m.group(1).replace(",", "."))
        if not (0 < percentual <= 90):
            percentual = None
    valor = None
    if percentual is None:
        m = re.search(r"R\$\s*([\d.,]+)\s*OFF", texto, re.IGNORECASE)
        if m:
            valor = _reais_texto(m.group(1))
    minima = None
    if re.search(r"(?i)sem\s+compra\s+m[ií]nima", texto):
        minima = 0.0
    else:
        m = re.search(
            r"(?i)(?:compra\s*m[ií]nima|m[ií]nimo|"
            r"(?:em\s+)?compras?\s+acima\s+de|acima\s+de)\s*:?\s*"
            r"(?:de\s*)?(R\$\s*[\d.,]+|[\d.,]+)", texto)
        if m:
            minima = _reais_texto(m.group(1))
    teto = None
    m = re.search(
        r"(?i)(?:desconto\s*m[aá]x(?:imo)?\.?|limite(?:\s+de\s+desconto)?|"
        r"teto(?:\s+de\s+desconto)?)\s*:?\s*(?:de\s*)?(R\$\s*[\d.,]+)",
        texto)
    if m:
        teto = _reais_texto(m.group(1))

    validade = None
    validade_texto = None
    m = re.search(
        r"(?i)\b(?:v[aá]lid[oa]s?|validade|vence(?:m)?|expira(?:m)?|"
        r"termina|acaba)\s*(?:at[eé]|em)?\s*"
        r"(?:(\d{4})-(\d{2})-(\d{2})|(\d{1,2})[./-](\d{1,2})"
        r"(?:[./-](\d{2,4}))?)", texto)
    if m:
        validade_texto = " ".join(m.group(0).split())
        if m.group(1):
            validade = _validade_epoch(
                int(m.group(3)), int(m.group(2)), int(m.group(1)), agora)
        else:
            ano = int(m.group(6)) if m.group(6) else None
            if ano is not None and ano < 100:
                ano += 2000
            validade = _validade_epoch(
                int(m.group(4)), int(m.group(5)), ano, agora)
    else:
        m = re.search(
            r"(?i)\b(?:(?:v[aá]lid[oa]s?|validade|vence(?:m)?|expira(?:m)?|"
            r"termina|acaba)\s*(?:at[eé]|em)?\s*(hoje|amanh[ãa])|"
            r"(?:somente|s[oó]|apenas)\s+(hoje))\b", texto)
        if m:
            validade_texto = " ".join(m.group(0).split())
            base = datetime.fromtimestamp(
                agora if agora is not None else time.time(), BRAZIL_TZ)
            alvo = base.date() + timedelta(
                days=1 if "amanh" in validade_texto.casefold() else 0)
            validade = datetime(alvo.year, alvo.month, alvo.day, 23, 59, 59,
                                tzinfo=BRAZIL_TZ).timestamp()
    # Link da mensagem e de afiliado de terceiro: nunca guardar/usar.
    return {"percentual": percentual, "valor": valor,
            "compra_minima": minima, "desconto_maximo": teto,
            "validade": validade, "validade_texto": validade_texto,
            "link": ""}


def parse_cupons(texto: str, fonte: str = "",
                 agora: float | None = None) -> list[Cupom]:
    """Extrai os cupons de uma mensagem de canal/grupo/oferta.

    Cada codigo usa as regras do seu trecho (canal oficial traz dois
    cupons com regras diferentes na mesma mensagem); "X ou Y" compartilha
    as regras seguintes. O que nao estiver escrito fica None.
    """
    if not texto:
        return []
    esgotados = set(parse_esgotados(texto))
    codigos = [c for c in _codigos_da_mensagem(texto) if c not in esgotados]
    if not codigos:
        return []
    posicoes = []
    for codigo in codigos:
        m = re.search(r"\b" + re.escape(codigo) + r"\b", texto)
        posicoes.append(m.start() if m else 0)
    regras: list[dict] = []
    for i, posicao in enumerate(posicoes):
        fim = posicoes[i + 1] if i + 1 < len(posicoes) else len(texto)
        regras.append(_regras_da_mensagem(texto[posicao:fim], agora))
    # "Use o Cupom: MELITO ou ICMELI 10% OFF": regra depois dos dois vale
    # para ambos; sem isso o primeiro ficaria sem regra conhecida.
    for i in range(len(codigos) - 1):
        entre = texto[posicoes[i]:posicoes[i + 1]]
        if re.search(r"(?i)\bou\s*$", entre.strip()):
            for chave, valor in regras[i + 1].items():
                if regras[i].get(chave) in (None, "") and valor not in (None, ""):
                    regras[i][chave] = valor
    capturado = agora if agora is not None else time.time()
    loja = escopo = None
    try:
        import kw_coupons
        loja = kw_coupons._store(texto)
        escopo = kw_coupons._escopo(texto)
    except Exception:
        loja, escopo = None, {}
    return [Cupom(codigo=codigo, fonte=fonte, capturado_em=capturado,
                  ultimo_visto_em=capturado, loja=loja, **(escopo or {}),
                  **regras[i])
            for i, codigo in enumerate(codigos)]


class Cupons:
    """Tabela de cupons no mesmo kw_auto.db da fila."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self._con = sqlite3.connect(self.db_path)
        self._con.execute(
            """CREATE TABLE IF NOT EXISTS cupons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo TEXT NOT NULL UNIQUE,
                percentual REAL, valor REAL,
                compra_minima REAL, desconto_maximo REAL,
                validade REAL, fonte TEXT NOT NULL DEFAULT '',
                link TEXT NOT NULL DEFAULT '',
                capturado_em REAL NOT NULL,
                ultimo_visto_em REAL,
                ativo INTEGER NOT NULL DEFAULT 1,
                esgotado INTEGER NOT NULL DEFAULT 0,
                testado_em REAL,
                teste_resultado TEXT NOT NULL DEFAULT '',
                teste_desconto REAL
            )""")
        # Migracao segura de banco antigo (colunas do teste no carrinho).
        colunas = {linha[1] for linha in
                   self._con.execute("PRAGMA table_info(cupons)")}
        for nome, tipo in (("esgotado", "INTEGER NOT NULL DEFAULT 0"),
                           ("testado_em", "REAL"),
                           ("teste_resultado", "TEXT NOT NULL DEFAULT ''"),
                           ("teste_desconto", "REAL"),
                           ("validade_texto", "TEXT"),
                           ("loja", "TEXT"),
                           ("expirado_em", "REAL"),
                           ("ultimo_visto_em", "REAL"),
                           ("escopo_tipo", "TEXT NOT NULL DEFAULT 'desconhecido'"),
                           ("escopo_valor", "TEXT"),
                           ("produto_titulo", "TEXT"),
                           ("produto_id", "TEXT")):
            if nome not in colunas:
                self._con.execute(
                    f"ALTER TABLE cupons ADD COLUMN {nome} {tipo}")
        # Cache do teste no carrinho por (cupom, produto): nao repetir o
        # vai-e-vem na conta do operador a cada ciclo.
        self._con.execute(
            """CREATE TABLE IF NOT EXISTS cupom_testes (
                codigo TEXT NOT NULL,
                produto_url TEXT NOT NULL,
                resultado TEXT NOT NULL,
                desconto REAL,
                preco_final REAL,
                motivo TEXT NOT NULL DEFAULT '',
                testado_em REAL NOT NULL,
                versao INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (codigo, produto_url)
            )""")
        colunas_testes = {linha[1] for linha in
                          self._con.execute("PRAGMA table_info(cupom_testes)")}
        if "versao" not in colunas_testes:
            self._con.execute(
                "ALTER TABLE cupom_testes ADD COLUMN"
                " versao INTEGER NOT NULL DEFAULT 1")
        self._con.execute(
            "UPDATE cupons SET ultimo_visto_em = capturado_em"
            " WHERE ultimo_visto_em IS NULL")
        self._con.execute(
            "UPDATE cupons SET esgotado = 1, ativo = 0"
            " WHERE expirado_em IS NOT NULL AND (esgotado = 0 OR ativo = 1)")
        # Reclassifica linhas antigas pelo dominio do link capturado
        # (ex.: NIKE15 com tidd.ly = Centauro) antes de neutralizar.
        self._con.execute(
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
        # Limpeza segura: link capturado era de afiliado de terceiro
        # (meli.la/tidd.ly do grupo). Nunca guardar nem postar.
        self._con.execute("UPDATE cupons SET link = '' WHERE link <> ''")
        self._con.commit()

    def fechar(self):
        self._con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fechar()

    def registrar(self, cupom: Cupom) -> Cupom:
        """Dedup por codigo, preservando a primeira captura.

        Recaptura em mensagem nova renova ultimo_visto_em (e o TTL sem
        validade) e reativa esgotado; historico antigo nao ressuscita
        cupom morto depois dele nem renova o prazo.
        """
        visto = cupom.ultimo_visto_em or cupom.capturado_em
        antigo = self.por_codigo(cupom.codigo)
        if antigo is not None:
            ultimo = antigo.ultimo_visto_em or antigo.capturado_em
            if visto < ultimo or (antigo.expirado_em is not None
                                  and visto <= antigo.expirado_em):
                self._con.execute(
                    "UPDATE cupons SET capturado_em = MIN(capturado_em, ?)"
                    " WHERE codigo = ?", (cupom.capturado_em, cupom.codigo))
                self._con.commit()
                return self.por_codigo(cupom.codigo)
        self._con.execute(
            """INSERT INTO cupons (codigo, percentual, valor, compra_minima,
                   desconto_maximo, validade, validade_texto, fonte, link,
                   capturado_em, ultimo_visto_em, ativo, esgotado, loja,
                   escopo_tipo, escopo_valor, produto_titulo, produto_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, 1, 0, ?, ?, ?, ?, ?)
               ON CONFLICT(codigo) DO UPDATE SET
                   percentual = COALESCE(excluded.percentual, cupons.percentual),
                   valor = COALESCE(excluded.valor, cupons.valor),
                   compra_minima = COALESCE(excluded.compra_minima, cupons.compra_minima),
                   desconto_maximo = COALESCE(excluded.desconto_maximo, cupons.desconto_maximo),
                   validade = COALESCE(excluded.validade, cupons.validade),
                   validade_texto = COALESCE(excluded.validade_texto, cupons.validade_texto),
                   fonte = excluded.fonte,
                   link = '',
                   loja = COALESCE(excluded.loja, cupons.loja),
                   escopo_tipo = CASE
                       WHEN excluded.escopo_tipo <> 'desconhecido'
                       THEN excluded.escopo_tipo ELSE cupons.escopo_tipo END,
                   escopo_valor = COALESCE(excluded.escopo_valor, cupons.escopo_valor),
                   produto_titulo = COALESCE(excluded.produto_titulo, cupons.produto_titulo),
                   produto_id = COALESCE(excluded.produto_id, cupons.produto_id),
                   ultimo_visto_em = excluded.ultimo_visto_em,
                   ativo = 1, esgotado = 0, expirado_em = NULL""",
            (cupom.codigo, cupom.percentual, cupom.valor, cupom.compra_minima,
             cupom.desconto_maximo, cupom.validade, cupom.validade_texto,
             cupom.fonte, cupom.capturado_em, visto, cupom.loja,
             cupom.escopo_tipo or "desconhecido", cupom.escopo_valor,
             cupom.produto_titulo, cupom.produto_id))
        self._con.commit()
        return self.por_codigo(cupom.codigo)

    def registrar_texto(self, texto: str, fonte: str = "",
                        capturado_em: float | None = None) -> list[Cupom]:
        """Mensagem de grupo/canal/manual: UMA fonte (tabela cupons).

        Parser do captador (kw_coupons.ingest_message) quando disponivel:
        loja, validade_texto e esgotado por loja. Fallback: parser local.
        Aviso de esgotado mata o cupom; recaptura reativa."""
        codigos: list[str] = []
        try:
            import kw_coupons
            resultado = kw_coupons.ingest_message(
                self.db_path, texto, fonte or "manual", capturado_em)
            codigos = [str(c).upper() for c in resultado.get("codigos") or []]
            # Aviso sem loja citada ("Cupom X esgotado") tambem mata.
            for codigo in parse_esgotados(texto):
                self.marcar_esgotado(codigo)
                if codigo not in codigos:
                    codigos.append(codigo)
            # ingest grava expirado_em; sincroniza com esgotado/ativo.
            self._con.execute(
                "UPDATE cupons SET esgotado = 1, ativo = 0"
                " WHERE expirado_em IS NOT NULL")
            self._con.commit()
        except Exception:
            for codigo in parse_esgotados(texto):
                self.marcar_esgotado(codigo)
            return [c for c in (self.registrar(c) for c in parse_cupons(
                texto, fonte=fonte, agora=capturado_em)) if c.utilizavel]
        ativos = []
        for codigo in codigos:
            cupom = self.por_codigo(codigo)
            if cupom and cupom.vigente() and cupom.utilizavel:
                ativos.append(cupom)
        return ativos

    def por_codigo(self, codigo: str) -> Cupom | None:
        linha = self._con.execute(
            "SELECT id, codigo, percentual, valor, compra_minima,"
            " desconto_maximo, validade, fonte, link, capturado_em, ativo,"
            " esgotado, testado_em, teste_resultado, teste_desconto,"
            " loja, validade_texto, expirado_em, ultimo_visto_em,"
            " escopo_tipo, escopo_valor, produto_titulo, produto_id"
            " FROM cupons WHERE codigo = ?", (codigo.upper(),)).fetchone()
        return self._da_linha(linha) if linha else None

    @staticmethod
    def _da_linha(linha) -> Cupom:
        return Cupom(id=linha[0], codigo=linha[1], percentual=linha[2],
                     valor=linha[3], compra_minima=linha[4],
                     desconto_maximo=linha[5], validade=linha[6],
                     fonte=linha[7], link="", capturado_em=linha[9],
                     ativo=linha[10], esgotado=linha[11] or 0,
                     testado_em=linha[12], teste_resultado=linha[13] or "",
                     teste_desconto=linha[14],
                     loja=linha[15] if len(linha) > 15 else None,
                     validade_texto=linha[16] if len(linha) > 16 else None,
                     expirado_em=linha[17] if len(linha) > 17 else None,
                     ultimo_visto_em=(linha[18] if len(linha) > 18
                                      and linha[18] is not None else linha[9]),
                     escopo_tipo=(linha[19] if len(linha) > 19 and linha[19]
                                  else "desconhecido"),
                     escopo_valor=linha[20] if len(linha) > 20 else None,
                     produto_titulo=linha[21] if len(linha) > 21 else None,
                     produto_id=linha[22] if len(linha) > 22 else None)

    def _vigentes(self, agora, ttl_horas, utilizaveis: bool) -> list[Cupom]:
        agora = time.time() if agora is None else agora
        ttl = cupom_sem_validade_horas() if ttl_horas is None else ttl_horas
        filtro = ("(loja IS NULL OR loja IN ('mercadolivre','amazon','shopee'))"
                  if utilizaveis else
                  "(loja IS NOT NULL AND loja NOT IN "
                  "('mercadolivre','amazon','shopee'))")
        linhas = self._con.execute(
            "SELECT id, codigo, percentual, valor, compra_minima,"
            " desconto_maximo, validade, fonte, link, capturado_em, ativo,"
            " esgotado, testado_em, teste_resultado, teste_desconto,"
            " loja, validade_texto, expirado_em, ultimo_visto_em,"
            " escopo_tipo, escopo_valor, produto_titulo, produto_id"
            " FROM cupons WHERE ativo = 1 AND esgotado = 0"
            f" AND expirado_em IS NULL AND {filtro}"
            " AND ((validade IS NOT NULL AND validade >= ?)"
            "      OR (validade IS NULL AND"
            "          COALESCE(ultimo_visto_em, capturado_em) + ? >= ?))"
            " ORDER BY COALESCE(ultimo_visto_em, capturado_em) DESC",
            (agora, ttl * 3600, agora)).fetchall()
        return [self._da_linha(linha) for linha in linhas]

    def ativos(self, agora: float | None = None,
               ttl_horas: float | None = None) -> list[Cupom]:
        """Utilizaveis: ML/Amazon/Shopee ou loja desconhecida. Cupom de
        outra loja (Centauro etc.) nunca entra aqui nem no cruzamento."""
        return self._vigentes(agora, ttl_horas, utilizaveis=True)

    def ignorados(self, agora: float | None = None,
                  ttl_horas: float | None = None) -> list[Cupom]:
        """Outra loja: visivel na aba, fora do cruzamento."""
        return self._vigentes(agora, ttl_horas, utilizaveis=False)

    def desativar(self, codigo: str) -> bool:
        cur = self._con.execute(
            "UPDATE cupons SET ativo = 0 WHERE codigo = ? AND ativo = 1",
            (codigo.upper(),))
        self._con.commit()
        return cur.rowcount > 0

    def marcar_esgotado(self, codigo: str) -> bool:
        """Cupom morto (aviso do grupo ou teste no carrinho que nao pegou):
        nunca mais anunciado nem testado, ate ser recapturado."""
        cur = self._con.execute(
            "UPDATE cupons SET esgotado = 1, ativo = 0,"
            " expirado_em = COALESCE(expirado_em, ?) WHERE codigo = ?",
            (time.time(), codigo.upper()))
        self._con.commit()
        return cur.rowcount > 0

    def registrar_teste(self, codigo: str, resultado: str,
                        desconto: float | None = None,
                        agora: float | None = None) -> None:
        self._con.execute(
            "UPDATE cupons SET testado_em = ?, teste_resultado = ?,"
            " teste_desconto = ? WHERE codigo = ?",
            (time.time() if agora is None else agora, resultado, desconto,
             codigo.upper()))
        self._con.commit()

    def teste_cache(self, codigo: str, produto_url: str,
                    validade_horas: float = 6.0,
                    agora: float | None = None) -> dict | None:
        """Resultado recente do teste (versao >= 2: carrinho limpo), ou None.

        Cache da versao 1 pode ter sido lido com carrinho acumulado e
        e ignorado: o cupom e testado de novo do jeito certo."""
        agora = time.time() if agora is None else agora
        linha = self._con.execute(
            "SELECT resultado, desconto, preco_final, motivo, testado_em"
            " FROM cupom_testes WHERE codigo = ? AND produto_url = ?"
            " AND versao >= 2",
            (codigo.upper(), produto_url)).fetchone()
        if not linha or agora - linha[4] > validade_horas * 3600:
            return None
        if linha[0] == "nao_testavel":
            # Falha transitoria do teste nao vale cache: retesta.
            return None
        return {"estado": linha[0], "desconto": linha[1],
                "preco_final": linha[2], "motivo": linha[3],
                "testado_em": linha[4], "cache": True}

    def registrar_teste_cache(self, codigo: str, produto_url: str,
                              resultado: dict,
                              agora: float | None = None) -> None:
        self._con.execute(
            "INSERT INTO cupom_testes (codigo, produto_url, resultado,"
            " desconto, preco_final, motivo, testado_em, versao)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(codigo, produto_url) DO UPDATE SET"
            " resultado = excluded.resultado, desconto = excluded.desconto,"
            " preco_final = excluded.preco_final, motivo = excluded.motivo,"
            " testado_em = excluded.testado_em, versao = excluded.versao",
            (codigo.upper(), produto_url, resultado.get("estado", ""),
             resultado.get("desconto"), resultado.get("preco_final"),
             resultado.get("motivo", ""),
             time.time() if agora is None else agora,
             int(resultado.get("versao_teste") or 2)))
        self._con.commit()

    def expirar_vencidos(self, agora: float | None = None,
                         ttl_horas: float | None = None) -> int:
        """Sai dos ativos: validade escrita vencida ou TTL sem reaparecer."""
        agora = time.time() if agora is None else agora
        ttl = cupom_sem_validade_horas() if ttl_horas is None else ttl_horas
        cur = self._con.execute(
            "UPDATE cupons SET ativo = 0 WHERE ativo = 1 AND ("
            " (validade IS NOT NULL AND validade < ?)"
            " OR (validade IS NULL AND"
            "     COALESCE(ultimo_visto_em, capturado_em) + ? < ?))",
            (agora, ttl * 3600, agora))
        self._con.commit()
        return cur.rowcount


def _prioridade_cupom(cupom: Cupom, preco: float,
                      agora: float | None = None,
                      ttl_horas: float | None = None) -> tuple:
    desconto = cupom.desconto_para(preco)
    fator = cupom.fator_prioridade(agora, ttl_horas)
    # Codigo sem regra calculavel vale como desconto simbolico para a
    # penalidade de vencimento tambem ordenar entre eles.
    efetivo = (desconto if desconto > 0 else 0.01) * fator
    return (efetivo, desconto,
            cupom.ultimo_visto_em or cupom.capturado_em)


def cupons_compativeis(cupons: list[Cupom], preco: float,
                       agora: float | None = None,
                       loja: str | None = None,
                       ttl_horas: float | None = None,
                       titulo: str | None = None,
                       categoria: str | None = None,
                       url: str | None = None) -> list[Cupom]:
    """Compativeis do melhor para o pior; perto de expirar perde prioridade.

    Outra loja fora da esteira nunca entra. Escopo restrito
    (produto/categoria/marca/loja oficial) so entra casando com
    titulo/categoria/url da oferta. Desconhecido/selecionados entra
    como candidato: teste no carrinho decide. Expirado nunca entra.
    Escopo conhecido que casa vale mais que desconhecido.
    """
    def chave(c):
        efetivo, desconto, visto = _prioridade_cupom(c, preco, agora, ttl_horas)
        return (1 if c.escopo_conhecido else 0, efetivo, desconto, visto)
    return sorted(
        (c for c in cupons
         if c.compativel(preco, agora, ttl_horas, titulo=titulo,
                         categoria=categoria, url=url, loja=loja)),
        key=chave, reverse=True)


def melhor_cupom(cupons: list[Cupom], preco: float,
                 agora: float | None = None,
                 ttl_horas: float | None = None, **contexto) -> Cupom | None:
    """Cupom compativel que mais derruba o preco, com penalidade de prazo."""
    compativeis = cupons_compativeis(cupons, preco, agora,
                                    ttl_horas=ttl_horas, **contexto)
    return compativeis[0] if compativeis else None


def bonus_cupom(cupons: list[Cupom], preco: float,
                agora: float | None = None,
                ttl_horas: float | None = None, **contexto) -> float:
    """Esteira guiada por cupom: oferta com cupom compativel sobe na fila."""
    cupom = melhor_cupom(cupons, preco, agora, ttl_horas, **contexto)
    if not cupom:
        return 0.0
    desconto = cupom.desconto_para(preco)
    if desconto > 0 and preco > 0:
        bonus = 25.0 + min(25.0, desconto / preco * 100)
    else:
        bonus = 25.0  # codigo compativel sem percentual conhecido
    return round(bonus * cupom.fator_prioridade(agora, ttl_horas), 2)

def cupom_dict(cupom: Cupom, ttl_horas: float | None = None) -> dict:
    dados = asdict(cupom)
    dados["expira_em"] = cupom.expira_em(ttl_horas)
    dados["validade_informada"] = cupom.validade is not None
    dados["link"] = ""  # link de terceiro nunca sai
    dados["utilizavel"] = cupom.utilizavel
    return dados
