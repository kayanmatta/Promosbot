"""Amostra explícita M.2.3 no backend do painel, sem servidor público ou canais."""
import argparse
import asyncio
import secrets
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pyotp

from .auth import Auth
from .catalog import Catalog
from .discovery import Discovery, environment, lab, keyword_search, Search, item_lookup
from .api_health import mode_of
import json
from collections import Counter
from .server import ORIGIN, create_app


async def validate_adaptive(seconds):
    """Executa os mesmos turnos automáticos, sem publicar nem iniciar servidor."""
    catalog=Catalog()
    service=Discovery(catalog,environment(),validation=True)
    if not service.info()["shopee"]:
        raise lab.Stop("desativada")
    started=time.time()
    service.deadline=time.monotonic()+seconds
    with catalog.db() as db:
        start=db.execute("SELECT coalesce(max(rowid),0) FROM api_attempts").fetchone()[0]
    print("Intervalo",service.interval,"Orçamento",service.budget,"Janela",seconds,flush=True)
    failures=0
    reason="tempo"
    while time.monotonic()+2<service.deadline:
        with catalog.db() as db:
            if db.execute("SELECT 1 FROM requests WHERE kind='jobs' AND at>?",(started,)).fetchone():
                reason="atividade externa"
                break
        begin=time.monotonic()
        try:
            spec=service.plan()
        except lab.Stop as exc:
            reason=str(exc)
            break
        service.run(spec,True)
        job=service.status
        print(mode_of(spec),job["state"],job.get("reason"),job.get("returned"),job.get("created"),
              "tentativas",service.attempts,flush=True)
        if job.get("reason") in ("autenticacao","http_401","http_403","http_429","limite_remoto",
                                  "orcamento","ocupado","transporte","fonte_indisponivel"):
            reason=job["reason"]
            break
        failures=failures+1 if job["state"]=="error" else 0
        if failures>=3 or service.attempts>=60:
            reason="falhas consecutivas" if failures>=3 else "60 tentativas"
            break
        await asyncio.sleep(max(0,min(begin+service.interval,service.deadline)-time.monotonic()))
    ids,created,changed=service.observed,service.created,service.changed
    with catalog.db() as db:
        sample=db.execute("""SELECT category,state,provenance FROM offers WHERE market='shopee'
            AND id IN (SELECT value FROM json_each(?))""",(json.dumps(sorted(ids)),)).fetchall()
        print("Por modalidade",[tuple(r) for r in db.execute(
            "SELECT mode,outcome,code,count(*) FROM api_attempts WHERE rowid>? GROUP BY 1,2,3",(start,))])
    print("Parada",reason,"Duração",round(time.time()-started),"Tentativas",service.attempts)
    print("IDs",len(service.sample_ids),"repetições",service.repetitions,"retidos",len(ids),
          "novos",len(created),"atualizados",len(changed-created),"inalterados",len(ids-created-changed))
    print("Estados",Counter(r[1] for r in sample),"Categorias",Counter(r[0] for r in sample if r[1]!="rejeitados"))
    print("Descartes",service.sample_reasons)


async def validate(control=False):
    catalog = Catalog()
    env = environment()
    env["SHOPEE_API_MAX_RETRIES"]=str(min(1,int(env.get("SHOPEE_API_MAX_RETRIES") or 0)))
    config = lab.Client(env)
    # Consentimento explícito --real, em memória e sem alterar a rotina ou o ambiente.
    service = Discovery(catalog,dict(env,SHOPEE_API_ENABLED="true"),validation=True)
    headers = {"origin": ORIGIN, "x-kw-request":"admin"}
    with tempfile.TemporaryDirectory() as d:
        now = int(time.time())
        auth = Auth(Path(d),lambda:now-30)
        pwd = secrets.token_urlsafe(24)
        otp = pyotp.TOTP(pyotp.random_base32())
        auth.provision("kayan",pwd,otp.secret,otp.at(now-30))
        auth.clock = time.time
        app = create_app(auth,discovery=service)
        async with httpx.AsyncClient(base_url=ORIGIN,transport=httpx.ASGITransport(app=app)) as client:
            resp = await client.post("/api/login",headers=headers,json=dict(username="kayan",password=pwd,code=otp.now()))
            resp.raise_for_status()
            with catalog.db() as db:
                start = db.execute("SELECT coalesce(max(rowid),0) FROM api_attempts").fetchone()[0]
                before = {r[0]:r[1] for r in db.execute("SELECT id,revision FROM offers WHERE origin='API' AND market='shopee'")}
            queue = [Search(mode="popular",pages=3), Search(mode="keyword",term="fone",pages=3)]
            queue.extend(keyword_search(i) for i in (36,1,38,3,4,43,5,6,44,9,46,11,48,13,25,59,30,34))
            queue.extend([Search(mode="category",term="100578"),Search(mode="category",term="101998"),
                          Search(mode="recommended",pages=2)])
            if control:
                queue=[Search(mode="category",term=term) for term in ("100578","101218","100198","101998","100287","101999")]
            ids = set()
            total = 0
            checked = False
            while queue and service.attempts<min(60,config.limit):
                spec = queue.pop(0)
                if mode_of(spec) in service.info()["health"]["paused"]:
                    continue
                res = await client.post("/api/discovery/search",headers=headers,json=spec.model_dump())
                if res.status_code!=202:
                    print("interrompida",res.status_code)
                    break
                while True:
                    job=(await client.get("/api/discovery/status")).json()
                    if job["state"]!="running":
                        break
                    await asyncio.sleep(.25)
                total += job.get("returned",0)
                print(mode_of(spec),{k:job.get(k) for k in ("state","reason","returned","done","skipped","irrelevant","duplicates","decisions")},service.attempts,flush=True)
                if job.get("route") and job["state"]!="cached":
                    with catalog.db() as db:
                        ids.update(r[0] for r in db.execute(
                            "SELECT value FROM routes,json_each(routes.ids) WHERE routes.key=?",(job["route"],)))
                if job.get("reason") in ("autenticacao","http_401","http_403","http_429","limite_remoto","orcamento","transporte"):
                    break
                if ids and not checked and not control:
                    queue.insert(1,item_lookup(sorted(ids)[0]))
                    checked=True
                if queue:
                    await asyncio.sleep(max(3.1,config.interval+.1))
            await client.post("/api/logout",headers=headers,json={})
            with catalog.db() as db:
                sample = db.execute("""SELECT id,category,state,revision,data FROM offers
                    WHERE market='shopee' AND id IN (SELECT value FROM json_each(?))""",(json.dumps(sorted(ids)),)).fetchall()
                print("Por modalidade",[tuple(r) for r in db.execute(
                    "SELECT mode,outcome,code,count(*) FROM api_attempts WHERE rowid>? GROUP BY 1,2,3",(start,))])
            changes = Counter("novo" if r[0] not in before else "atualizado" if before[r[0]]!=r[3]
                              else "inalterado" for r in sample)
            for r in sample:
                if r[2]=="rejeitados":
                    service.sample_reasons.update(json.loads(r[4])["vetos"].split())
            print("Recebidos",total,"IDs",len(service.sample_ids),"retidos",len(ids),changes,
                  Counter(r["state"] for r in sample),Counter(r["category"] for r in sample if r["state"]!="rejeitados"))
            print("Vetos",service.sample_reasons)
            print("Amostra",json.dumps(sorted(ids)))
            print("Tentativas",service.attempts,
                  datetime.now(timezone.utc).isoformat())


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--real",action="store_true",required=True)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--control",action="store_true")
    group.add_argument("--adaptive",type=int,metavar="SEGUNDOS")
    args=parser.parse_args()
    try:
        if args.adaptive is not None:
            if not 1<=args.adaptive<=900:
                parser.error("Use 1 a 900 segundos")
            asyncio.run(validate_adaptive(args.adaptive))
        else:
            asyncio.run(validate(args.control))
    except Exception as exc:
        raise SystemExit("Interrompido: "+type(exc).__name__) from None
