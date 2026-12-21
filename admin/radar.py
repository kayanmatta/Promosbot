"""Entrada editorial no catálogo privado. Nenhuma resolução de URL ou entrega."""
import json
import re
import secrets
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from urllib.parse import parse_qsl, urlsplit, unquote

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from destinations import AWIN, allowed_url
from formatter import money
from tools.global_catalog import NAMES
from utils import normalize
from .catalog import digest


class Archive(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    market: Literal["shopee", "mercadolivre", "amazon", "kabum"]
    key: str = Field(pattern=r"^manual-[a-f0-9]{32}$")
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, str_max_length=400)
    market: Literal["shopee", "mercadolivre", "amazon", "kabum"]
    nome: str = Field(min_length=1, max_length=180)
    anuncio: str = ""
    marca: str = ""
    modelo: str = ""
    categoria: str = ""
    subcategoria: str = ""
    recebido_link: str = Field("", max_length=1200)
    original: str = Field("", max_length=1200)
    afiliado: str = Field("", max_length=1200)
    preco: str = ""
    referencia: str = ""
    cupom: str = ""
    condicoes: str = ""
    unidades: str = ""
    variante: str = ""
    frete: str = ""
    pagamento: str = ""
    pix: str = ""
    preco_cupom: str = ""
    prova_cupom: str = ""
    condicao: Literal["", "novo", "usado", "recondicionado"] = ""
    natureza: Literal["", "real", "ficticia"] = ""
    disponibilidade: Literal["", "disponivel", "indisponivel"] = ""
    prova_comercial: str = ""
    prova_afiliado: str = ""
    imagem: str = Field("", max_length=1200)
    autorizada: bool = False
    vendedor: str = ""
    comprovante_loja: str = ""
    nota: str = ""
    avaliacoes: str = ""
    vendas: str = ""
    fonte: Literal["manual", "externa", "watchlist", "campanha", "descoberta"] = "manual"
    observado: str = ""
    notas: str = ""
    key: str = Field("", pattern=r"^(manual-[a-f0-9]{32})?$")
    revision: str = Field("", pattern=r"^([a-f0-9]{64})?$")

    @model_validator(mode="after")
    def validate_fields(self):
        if bool(self.key) != bool(self.revision) or self.categoria and self.categoria not in NAMES:
            raise ValueError("categoria ou versão")
        if self.anuncio:
            self.anuncio = self.anuncio.upper()
            if self.market == "mercadolivre":
                self.anuncio = re.sub(r"^MLB-", "MLB", self.anuncio)
                if self.anuncio.isdecimal():
                    self.anuncio = "MLB" + self.anuncio
            patterns = {"mercadolivre": r"MLB[0-9]{1,20}", "amazon": r"[A-Z0-9]{10}"}
            if not re.fullmatch(patterns.get(self.market, r"[0-9]{1,20}"), self.anuncio):
                raise ValueError("identificador")
        for field, value in self.model_dump().items():
            if not isinstance(value, str) or not value:
                continue
            clean = unquote(value)
            if (not clean.isprintable() or re.search(
                    r"(?i)[<>\\]|javascript:|\bdata:|bearer\s|(?:secret|password|token|signature|api[_-]?key|authorization|senha)\s*[:=]", clean)):
                raise ValueError("conteúdo")
            if field in ("original", "afiliado", "imagem", "recebido_link"):
                if (not valid_url(self.market, "original" if field == "recebido_link" else field, value)
                        or re.search(r"%(?![0-9a-fA-F]{2})", value)):
                    raise ValueError("URL")
            elif "://" in value:
                raise ValueError("use os campos de links")
        if self.imagem and not self.autorizada:
            raise ValueError("direito de imagem")
        for field in ("preco", "referencia", "pix", "preco_cupom", "frete", "nota"):
            value = getattr(self, field)
            if not value:
                continue
            if not re.fullmatch(r"[0-9]{1,9}([.,][0-9]{1,2})?", value):
                raise ValueError("valor")
            number = Decimal(value.replace(",", "."))
            if field in ("preco", "referencia", "pix", "preco_cupom") and not number or field == "nota" and number > 5:
                raise ValueError("valor")
            setattr(self, field, format(number, ".2f"))
        for field in ("avaliacoes", "vendas", "unidades"):
            value = getattr(self, field)
            if value and (not re.fullmatch("[0-9]{1,12}", value) or field == "unidades" and int(value) == 0):
                raise ValueError("quantidade")
        if self.observado:
            dt = datetime.fromisoformat(self.observado.replace("Z", "+00:00"))
            if not dt.tzinfo or dt > datetime.now(timezone.utc):
                raise ValueError("data")
        return self


def valid_url(market, field, url):
    # Somente referência textual. Nunca enviar ao proxy de imagens.
    if not url.startswith("https://"):
        return False
    if field == "imagem":
        domains = {"shopee": ("susercontent.com", "shopee.com.br"),
                   "mercadolivre": ("mlstatic.com",), "amazon": ("media-amazon.com", "ssl-images-amazon.com"),
                   "kabum": ("kabum.com.br",)}
        try:
            p = urlsplit(url)
            host = p.hostname or ""
            return (bool(re.fullmatch(r"[a-z0-9.-]+", host)) and p.netloc == host
                    and any(host == d or host.endswith("." + d) for d in domains[market])
                    and bool(p.path.strip("/")) and not p.query and not p.fragment)
        except ValueError:
            return False
    if not allowed_url(market, url, affiliate=field == "afiliado"):
        return False
    p = urlsplit(url)
    if market == "kabum" and any(p.hostname == d or p.hostname.endswith("." + d) for d in AWIN):
        if field != "afiliado" or not p.path.strip("/"):
            return False
        for name, value in parse_qsl(p.query, keep_blank_values=True):
            if name.lower() == "ued":
                if not valid_url("kabum", "original", value):
                    return False
            elif "://" in unquote(value):
                return False
        return "://" not in unquote(p.path + p.fragment)
    return bool(p.path.strip("/")) and not re.search(r"(?i)https?://", unquote(url[8:]))


def reference(url):
    if not url:
        return ""
    p = urlsplit(url)
    return p.hostname + p.path.rstrip("/")


def save(catalog, draft, actor):
    market, key = draft.market, draft.key or "manual-" + secrets.token_hex(16)
    with catalog.db() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT revision,data FROM offers WHERE market=? AND id=? AND origin='manual'",
                         (market, key)).fetchone()
        if draft.key and (not old or old["revision"] != draft.revision or json.loads(old["data"]).get("arquivado")):
            raise HTTPException(409, "Ficha alterada ou indisponível. Atualize a lista.")
        ref = reference(draft.original)
        if draft.anuncio and db.execute("SELECT 1 FROM offers WHERE market=? AND id=?",
                                        (market, draft.anuncio)).fetchone():
            raise HTTPException(409, "Identificador já presente na descoberta.")
        # Apenas referências compactas para comparar rascunhos dentro da transação.
        context = dict(ad=draft.anuncio, url=digest(ref) if ref else "",
                       received=digest(draft.recebido_link) if draft.recebido_link else "",
                       link=digest(draft.afiliado) if draft.afiliado else "", title=digest(normalize(draft.nome)))
        duplicate, similar = db.execute("""
            SELECT max((:ad<>'' AND json_extract(context,'$.ad')=:ad)
                    OR (:url<>'' AND json_extract(context,'$.url')=:url)
                    OR (:link<>'' AND json_extract(context,'$.link')=:link)
                    OR (:received<>'' AND json_extract(context,'$.received')=:received)),
                   max(json_extract(context,'$.title')=:title)
            FROM offers WHERE market=:market AND origin='manual' AND id<>:key""",
            dict(context, market=market, key=key)).fetchone()
        if duplicate:
            raise HTTPException(409, "Anúncio ou link já cadastrado no Radar.")
        now = int(time.time())
        prior = json.loads(old["data"]) if old else {}
        fields = draft.model_dump(exclude={"key", "revision"})
        missing = [label for field, label in (("preco", "preço"), ("original", "URL original"),
                   ("categoria", "categoria"), ("observado", "data de observação"),
                   ("vendedor", "vendedor")) if not fields[field]]
        if draft.cupom and not draft.condicoes:
            missing.append("condições do cupom")
        data = dict(id=key, marketplace=market, entrada=fields, origem="manual",
                    recebido=prior.get("recebido", now), criado_por=prior.get("criado_por", actor),
                    editado_por=actor, versao=prior.get("versao", 0)+1,
                    nome=draft.nome, categoria=draft.categoria or None, variante=draft.variante or None,
                    marca=draft.marca or None, modelo=draft.modelo or None,
                    preco=float(draft.preco) if draft.preco else None,
                    vendas=int(draft.vendas) if draft.vendas else None,
                    nota=float(draft.nota) if draft.nota else None,
                    link_status="pendente" if draft.afiliado else "ausente",
                    procedencia="insuficiente", decisao="revisao", publicavel=False, qualificada=False,
                    etapa="complementar" if missing else "validar", faltam=missing)
        revision = digest(data)
        catalog.write_revision(db, market, key, data, now, "", context, revision)
    return dict(key=key, revision=revision, similar=bool(similar))


def archive(catalog, request, actor):
    with catalog.db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT data,revision,context FROM offers WHERE market=? AND id=? AND origin='manual'",
                         (request.market, request.key)).fetchone()
        if not row or row["revision"] != request.revision:
            raise HTTPException(409, "Ficha alterada ou indisponível.")
        data = json.loads(row["data"])
        if data.get("arquivado"):
            raise HTTPException(409, "Ficha já arquivada.")
        now = int(time.time())
        data.update(arquivado=True, arquivado_em=now, arquivado_por=actor,
                    editado_por=actor, versao=data["versao"]+1,
                    publicavel=False, qualificada=False, decisao="revisao")
        revision = digest(data)
        catalog.write_revision(db, request.market, request.key, data, now, "",
                               json.loads(row["context"]), revision)
    return {"key": request.key, "revision": revision}


def inbox(catalog, page):
    with catalog.db() as db:
        db.execute("BEGIN")
        total = db.execute("SELECT count(*) FROM offers WHERE origin='manual' AND coalesce(json_extract(data,'$.arquivado'),0)=0").fetchone()[0]
        rows = db.execute("""SELECT data,revision,atualizado, EXISTS(
            SELECT 1 FROM offers api WHERE api.market=m.market
            AND api.id=json_extract(m.data,'$.entrada.anuncio')) AS linked
            FROM offers m WHERE origin='manual' AND coalesce(json_extract(m.data,'$.arquivado'),0)=0 ORDER BY atualizado DESC,rowid DESC LIMIT 12 OFFSET ?""",
            ((page-1)*12,))
        result = []
        for row in rows:
            data = json.loads(row[0])
            data.update(revision=row[1], atualizado=row[2], linked=bool(row[3]),
                        valor=money(data["preco"]) if data["preco"] is not None else None)
            result.append(data)
        return dict(total=total, items=result, categories=NAMES)
