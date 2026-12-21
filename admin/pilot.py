"""Reserva editorial no destino simulado. Sem transportes de rede."""
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from affiliate import Link
from commercial import Availability
from config import Settings
from formatter import format_plain, money
from models import Product
from revalidation import review
from shopee_curation import option_conflicts_with_title, policy
from storage import SeenStore
from . import radar, radar_input

DEST = "simulado"
TTL = timedelta(minutes=10)


class Action(radar.Archive):
    action: Literal["preview", "approve", "reserve", "copy", "copied", "simulated", "failed", "unknown"]
    destino: Literal["simulado"]
    confirmado: bool = False
    disponivel: bool = False
    preco: str = Field("", pattern=r"^(?:[0-9]{1,9}(?:[.,][0-9]{1,2})?)?$")
    variante: str = Field("", max_length=400)
    evidencia: str = Field("", max_length=240)


def require(ok, message):
    if not ok:
        raise HTTPException(409, message)


def prepare(row, now):
    d = radar.Draft(**row["entrada"])
    require(not row.get("arquivado") and row.get("decisao") != "rejeitados"
            and d.market != "kabum" and d.natureza == "real", "Ficha indisponível ou realidade pendente.")
    require(all((d.anuncio, d.original, d.afiliado, d.preco, d.vendedor, d.variante, d.observado,
                 d.categoria, d.prova_comercial, d.prova_afiliado, d.comprovante_loja))
            and d.condicao == "novo" and d.disponibilidade == "disponivel",
            "Complete identificação, preço, variante, links, condição, estoque e evidências.")
    require(radar_input.interpret(d.original)["campos"].get("anuncio") == d.anuncio,
            "URL original e ID do anúncio precisam coincidir.")
    require(not option_conflicts_with_title(d.nome, d.variante) and "|" not in d.variante,
            "Identifique uma única opção compatível com o anúncio.")
    for field in (d.variante, d.prova_afiliado, d.prova_comercial, d.comprovante_loja,
                  d.prova_cupom, d.condicoes):
        require(not re.search(r"(?i)\b(?:pendente|a verificar|a confirmar|desconhecid[oa]|não verificad[oa])\b", field),
                "A ficha contém evidência pendente de verificação.")
    require(not re.search(r"(?i)\b(?:cupom|desconto|fict[ií]ci[oa]|simula(?:do|ção))\b|\d\s*%|R\$", d.nome),
            "Use o nome do produto sem alegações promocionais ou marcadores de simulação.")
    # Aplicar os vetos de produto já aprovados às três entradas editoriais.
    veto = policy("shopee", d.categoria, d.nome)
    require(not veto, "Veto comercial: " + str(veto))
    require(not d.pagamento or d.pagamento.casefold() == "pix" and d.pix,
            "Pagamento sem base verificável para a prévia.")
    if any((d.cupom, d.condicoes, d.preco_cupom, d.prova_cupom)):
        require(all((d.cupom, d.condicoes, d.preco_cupom, d.prova_cupom))
                and Decimal(d.preco_cupom) < Decimal(d.preco), "Cupom incompleto ou preço incompatível.")
    p = Product(d.market, d.anuncio, d.nome, d.original, float(d.preco), seller=d.vendedor,
                affiliate_url=d.afiliado, fetched_at=now,
                availability=Availability("available", "manual", now.isoformat(), confidence="verified"))
    require(review(p, Settings(require_affiliate=True, availability_policy="strict"),
                   Link(d.afiliado, True), now).allowed, "Revalidação comercial pendente.")
    lines = [f"Vendedor: {d.vendedor}", f"Opção: {d.variante}"]
    if d.pix:
        lines.append("No Pix: " + money(float(d.pix)))
    if d.cupom:
        lines.append(f"Com cupom {d.cupom}: {money(float(d.preco_cupom))} · {d.condicoes}")
    message = format_plain(p, d.afiliado, "Link de afiliado. Podemos receber comissão.")
    return d, p, message + "\n" + "\n".join(lines)


def run(catalog, req, actor, *, now=None):
    now = now or datetime.now(timezone.utc)
    # O mesmo bloqueio de escrita usado em radar.save/archive serializa ações e edições.
    with catalog.db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT data,revision FROM offers WHERE market=? AND id=? AND origin='manual'",
                         (req.market, req.key)).fetchone()
        require(row, "Ficha indisponível.")
        reporting = req.action in ("unknown", "failed")
        if not reporting:
            require(row["revision"] == req.revision, "Reabra a versão atual da ficha.")
            d, p, message = prepare(json.loads(row["data"]), now)
        with SeenStore(str(catalog.path.with_name("pilot.sqlite"))) as queue:
            name = "approval:" + req.key
            approval = json.loads(queue.get_kv(name) or "{}")
            dedupe = approval.get("listing") if reporting else p.dedupe_key
            job = queue.conn.execute("SELECT id,state FROM delivery_queue WHERE dedupe_key=? AND channel=?",
                                     (dedupe, DEST)).fetchone()
            if req.action == "preview":
                return dict(state="preview", message=message, reservation=job[1] if job else None)
            if req.action == "approve":
                require(req.confirmado and not job and not queue.get_kv("reserved:"+req.key),
                        "Confirme destino e evidências de uma ficha sem reserva.")
                approval = dict(revision=req.revision, expires=(now+TTL).timestamp(), actor=actor,
                                destination=DEST, listing=dedupe)
                queue.set_kv(name, json.dumps(approval))
                state = "approved"
            else:
                require(approval.get("revision") == req.revision, "Aprovação da versão atual necessária.")
                if req.action in ("reserve", "copy"):
                    require(now.timestamp() < approval["expires"], "Aprovação expirada.")
                if req.action == "reserve" and (not job or job[1] == "PENDING"):
                    require(req.confirmado and req.preco and req.variante
                            and re.fullmatch(r"[\w .,()-]{8,240}", req.evidencia),
                            "Informe a reconferência de preço, opção, disponibilidade e condições.")
                    if not req.disponivel or req.variante != d.variante or Decimal(req.preco.replace(",", ".")) != Decimal(d.preco):
                        queue.set_kv(name, json.dumps({"invalidated": now.isoformat(), "actor": actor}))
                        raise HTTPException(409, "Reconferência divergente. Revise a ficha e aprove novamente.")
                    queue.set_kv("verification:"+req.key, json.dumps(dict(actor=actor, at=now.isoformat(),
                                 revision=req.revision, evidence=req.evidencia, price=d.preco, variant=d.variante)))
                    queue.stage([(p, [DEST], datetime.fromtimestamp(approval["expires"], timezone.utc))], now)
                    require(queue.claim(p, DEST, now), "Reserva indisponível.")
                    queue.set_kv("reserved:"+req.key, dedupe)
                    state = "PROCESSING"
                else:
                    require(job, "Reserve a entrega simulada primeiro.")
                    state = job[1]
                    if req.action in ("failed", "unknown", "simulated"):
                        target = {"failed":"FAILED", "unknown":"UNKNOWN", "simulated":"SENT"}[req.action]
                        require(state in ("PROCESSING", target), "Resultado já registrado.")
                        if state == "PROCESSING":
                            queue.finish(job[0], target, now)
                        state = target
                    elif req.action in ("copy", "copied"):
                        require(state == "PROCESSING", "Entrega encerrada.")
            queue.set_kv("event:"+req.key+":"+now.isoformat()+":"+req.action,
                         json.dumps([actor, req.action, state, req.revision, DEST]))
            return dict(state=state, message=message if req.action=="copy" else "")
