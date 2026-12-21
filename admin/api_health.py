"""Estado privado por rota Shopee, compartilhado por processos e reinícios."""
import json
import random
import re
import time

from tools import shopee_api_lab as lab


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS api_health(
        mode TEXT PRIMARY KEY, failures INTEGER NOT NULL DEFAULT 0, pause REAL DEFAULT 0,
        success INTEGER, outcome TEXT, code TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS api_attempts(
        stamp INTEGER, mode TEXT, page INTEGER, size INTEGER, category TEXT,
        request_id TEXT, outcome TEXT, code TEXT, ms INTEGER)""")
    db.execute("CREATE TABLE IF NOT EXISTS rotation(name TEXT PRIMARY KEY, step INTEGER NOT NULL)")


def mode_of(spec):
    return spec.mode + ("_sales" if spec.by_sales and spec.mode!="popular" else "")


def gate(catalog, mode):
    with catalog.db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT pause FROM api_health WHERE mode=?", (mode,)).fetchone()
        if row and row[0]:
            now = time.time()
            if row[0] > now:
                raise lab.Stop("pausa_modalidade")
            # Um único teste de recuperação. Uma queda do processo não trava a rota.
            db.execute("UPDATE api_health SET pause=? WHERE mode=?", (now+120,mode))
            return True
    return False


def health(catalog):
    with catalog.db() as db:
        rows = db.execute("SELECT * FROM api_health ORDER BY mode").fetchall()
        limited = db.execute("SELECT max(at) FROM requests WHERE kind='shopee_pause'").fetchone()[0]
    now = time.time()
    pauses = {r["mode"]:int(r["pause"]) for r in rows if r["pause"]>now}
    if limited and limited+3600>now:
        pauses["global"] = int(limited+3600)
    return dict(last_success=max((r["success"] or 0 for r in rows),default=0),
                paused=pauses, degraded=any(r["failures"] for r in rows) or bool(pauses))


def record(catalog,spec,page,size,outcome,code,request_id,ms):
    mode = mode_of(spec)
    ok = outcome in ("ok","empty")
    now = time.time()
    with catalog.db() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO api_health(mode) VALUES(?)",(mode,))
        prev = db.execute("SELECT failures FROM api_health WHERE mode=?", (mode,)).fetchone()[0]
        failures = 0 if ok else min(prev+1, 6)
        pause = now+min(3600,300*2**(failures-2)+random.uniform(0,20)) if failures>=2 else 0
        db.execute("""UPDATE api_health SET failures=?,pause=?,success=coalesce(?,success),
                      outcome=?,code=? WHERE mode=?""",
                   (failures,pause,int(now) if ok else None,outcome,code,mode))
        db.execute("INSERT INTO api_attempts VALUES(?,?,?,?,?,?,?,?,?)",
                   (int(now),mode,page,size,spec.term if spec.mode=="category" else None,
                    request_id,outcome,code,ms))
        db.execute("DELETE FROM api_attempts WHERE rowid <= (SELECT max(rowid)-5000 FROM api_attempts)")
    return bool(pause)


def request_id(obj, header):
    # Nunca persistir mensagens, termos livres, payloads ou cabeçalhos completos.
    candidates = [header]
    if isinstance(obj,dict):
        errors = obj.get("errors")
        for node in [obj]+(errors[:2] if isinstance(errors,list) else []):
            if isinstance(node,dict):
                message = node.get("message")
                if isinstance(message,str):
                    match = re.search(r"(?i)\brequest[ _-]?id\s*[:=]\s*([a-f0-9-]{12,80})(?=\s|$|[,.)])",message[:1024])
                    if match:
                        candidates.append(match[1])
                for block in (node,node.get("extensions")):
                    if isinstance(block,dict):
                        candidates.extend(block.get(k) for k in ("requestId","request_id","requestID"))
    for value in candidates:
        if isinstance(value,str) and re.fullmatch(r"[a-fA-F0-9-]{12,80}",value):
            return value
    return None


def page_request(catalog, client, spec, page, size, op, query):
    retries = client.retries
    client.retries = 0  # cada tentativa deve atravessar orçamento e registro
    try:
        for attempt in range(retries+1):
            probe = gate(catalog,mode_of(spec))
            label = str(page)
            client.codes.pop(label,None)
            client.request_id = None
            client.elapsed = 0
            data = None
            try:
                data = client.call(label,query).get(op)
                reason = client.events[label]
                if reason=="ok":
                    if (not isinstance(data,dict) or not isinstance(data.get("nodes"),list)
                            or len(data["nodes"])>size or not isinstance(data.get("pageInfo",{}),dict)
                            or type(data.get("pageInfo",{}).get("hasNextPage",False)) is not bool):
                        reason="resposta_invalida"
                    elif not data["nodes"]:
                        reason="empty"
            except lab.Stop as exc:
                reason = str(exc)
                if reason not in {"limite_remoto","autenticacao","http_401","http_403","http_429",
                                  "orcamento","cadencia_lenta","relogio","transporte","resposta_excessiva"}:
                    reason = "resposta_invalida"
                if reason in ("orcamento","limite_remoto","cadencia_lenta") and not client.elapsed:
                    raise
            codes = client.codes.get(label,[])
            code = codes[0] if codes else reason.removeprefix("http_") if reason.startswith("http_") else None
            kind = ("http" if reason.startswith("http_") else
                    "graphql" if reason in ("autenticacao","acesso","limite_remoto") else reason)
            if client.request_id and client.request_id in (client.secret,client.app):
                client.request_id = None
            opened = record(catalog,spec,page,size,kind,code,client.request_id,client.elapsed)
            if reason in ("ok","empty"):
                return data
            if reason=="graphql" and "10000" in codes:
                reason="graphql_10000"
            if (probe or opened or attempt>=retries or
                    reason not in ("transporte","http_502","http_503","http_504","graphql_10000")):
                raise lab.Stop(reason)
            time.sleep(min(8,2**attempt + random.uniform(0,0.5)))
    finally:
        client.retries = retries


def dashboard(catalog,limit,names,completed):
    """Instantâneo local da Shopee. Não consulta a rede nem reserva orçamento."""
    now = int(time.time())
    with catalog.db() as db:
        db.execute("BEGIN")
        used = db.execute("SELECT count(*) FROM requests WHERE kind='shopee' AND at>?",
                          (time.time()-3600,)).fetchone()[0]
        cycle = db.execute("SELECT step FROM rotation WHERE name='cycles'").fetchone()
        done = completed(db)
        categories = [dict(name=name,count=sum(i in done for i in range(j,3*len(names),len(names))))
                      for j,name in enumerate(names)]
        modes = [dict(r) for r in db.execute("""SELECT h.mode,h.failures,h.pause,h.success,h.outcome,h.code,
            count(a.mode) attempts,sum(CASE WHEN a.outcome IN ('ok','empty') THEN 1 ELSE 0 END) ok,
            max(CASE WHEN a.outcome NOT IN ('ok','empty') THEN a.stamp END) failure
            FROM api_health h LEFT JOIN api_attempts a ON a.mode=h.mode AND a.stamp>?
            GROUP BY h.mode ORDER BY h.mode""",(now-86400,))]
        attempts = [dict(r) for r in db.execute("""SELECT stamp,mode,page,size,category,outcome,code,ms
            FROM api_attempts ORDER BY rowid DESC LIMIT 20""")]
        failure = db.execute("SELECT max(stamp) FROM api_attempts WHERE outcome NOT IN ('ok','empty')").fetchone()[0]
        size = db.execute("SELECT count(*) FROM offers WHERE market='shopee' AND origin='API'").fetchone()[0]
        logs, trend = [], []
        counters = dict(created=0,updated=0,duplicates=0,rejected=0,excluded=0)
        measured = 0
        coverage = None
        for row in db.execute("""SELECT stamp,mode,summary FROM discovery_log
                WHERE stamp>? AND json_extract(summary,'$.market')='shopee' ORDER BY rowid DESC""",(now-86400,)):
            item = json.loads(row["summary"])
            if coverage is None and "coverage" in item:
                coverage = dict(item["coverage"], stamp=row["stamp"], mode=item["route_mode"], state=item["state"])
            if len(logs)<15:
                log = {key:item.get(key) for key in ("automatic","state","reason","pages","done","returned",
                        "created","updated","duplicates","discarded","term","first","last","streak","resume","following")}
                logs.append(dict(log,stamp=row["stamp"],mode=item.get("route_mode",row["mode"])))
            if "catalog_size" in item and len(trend)<24:
                trend.append(dict(stamp=row["stamp"],size=item["catalog_size"]))
            if row["mode"] not in ("shops","campaigns") and "created" in item:
                measured += 1
                for key in ("created","updated","duplicates"):
                    counters[key]+=item.get(key,0)
                counters["rejected"]+=item.get("decisions",{}).get("rejeitados",0)
                counters["excluded"]+=item.get("irrelevant",0)+item.get("off_query",0)
    return dict(now=now,limit=limit,used=used,cycle=1+(cycle[0] if cycle else 0),
                completed=len(done),total=3*len(names),categories=categories,modes=modes,
                attempts=attempts,logs=logs,trend=trend[::-1],size=size,counts=counters if measured else None,
                last_failure=failure,coverage=coverage,**health(catalog))
