"""Controle local de concorrência, custo e repetição da descoberta administrativa."""
import json
import os
from contextlib import contextmanager

from tools.shopee_api_lab import Stop
from .catalog import digest
from .reports import check


def number(env, key, default, maximum):
    try:
        value = int(env.get("SHOPEE_API_"+key, default))
    except (ValueError, TypeError):
        raise ValueError("SHOPEE_API_"+key) from None
    if not 1 <= value <= maximum:
        raise ValueError("SHOPEE_API_"+key)
    return value


def hourly(env):
    # O teto de 100 do laboratório é por execução, não por hora do painel.
    return min(number(env,"HOURLY_BUDGET",300,8000),number(env,"RATE_LIMIT",8000,8000))


def exclusive(catalog):
    """Trava do SO por catálogo, liberada inclusive se o processo cair."""
    return file_lock(catalog.path.with_name("discovery.lock"))


@contextmanager
def file_lock(path):
    if path.exists() or path.is_symlink():
        check(path)
    with path.open("a+b") as f:
        f.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Stop("ocupado") from None
        yield


def key(spec):
    return digest(["sales-v3",spec.model_dump()])


def recent(db, now):
    # Uma assinatura por conjunto de IDs, sem termos livres, preços ou vendedores.
    latest = {}
    for stamp,raw in db.execute("""SELECT stamp,summary FROM
            (SELECT rowid AS seq,stamp,summary FROM discovery_log ORDER BY rowid DESC LIMIT 2000)
            WHERE stamp>? AND json_extract(summary,'$.signature') IS NOT NULL ORDER BY seq DESC""",(now-86400,)):
        data = json.loads(raw)
        current = latest.setdefault(data["query"],data)
        if current["head"] == data["head"]:
            current.setdefault("windows",set()).add(data["signature"])
            current.setdefault("pages_seen",set()).update(data.get("page_hashes",[]))
    return latest


def feedback(summary, spec, stamp, previous, ids, page, more):
    signature = digest(sorted(ids))
    repeated = (signature == previous.get("signature")
                or spec._first>1 and signature in previous.get("windows",())
                or summary["reason"]=="pagina_repetida")
    if repeated and not summary["reason"]:
        summary["reason"]="conjunto_repetido"
    streak = min(3,previous.get("streak",0)+1) if repeated else 0
    # Continuar uma janela TOP/recomendações somente se há página inédita.
    head = previous.get("head",stamp) if spec._first>1 else stamp
    advance = (spec.mode in ("popular","recommended") and more and not repeated
               and not summary["skipped"] and not summary["reason"] and ids and stamp-head<3600)
    summary.update(query=key(spec),signature=signature,streak=streak,head=head,
                   first=spec._first,last=page,following=page+1 if advance else 1,
                   resume=stamp+(0 if advance else 900*2**streak))
