"""Trabalhos locais limitados. Sem acesso a destinos ou à fila de publicação."""
import json
import os
import re
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from collectors import MercadoLivreCollector
from collection_budget import Budget, Policy
from config import load_dotenv
from tools.shopee_api_study import SAMPLE
from tools import shopee_api_lab as lab
from . import adaptive, api_health
from .catalog import financial_history
from .coverage import diagnose
from .catalog import FEEDS, curate, digest, encode, prepare, text, shop_types, replacement
from tools.global_catalog import OUT, NAMES
from shopee_curation import api_row, normalize

# IDs validados no laboratório cobrem 14 classes. As demais usam termos, sem inventar IDs.
TERMS = tuple(t for _,t in SAMPLE) + (
    "mouse escritório", "webcam", "fone com fio", "microfone", "caixa de som bluetooth",
    "faca de cozinha", "barbeador elétrico", "boné", "comedouro pet", "notebook gamer",
    "monitor", "ssd", "placa de vídeo", "console ps5", "smartwatch", "projetor",
    "smartphone", "tablet", "parafusadeira", "cadeira gamer", "robô aspirador", "relógio de pulso",
)
# Termos servem somente para localizar anúncios, nunca como prova de fabricante.
SPECIFIC = (
    ("JBL Tune 520BT","fone bluetooth QCY"), ("tênis Adidas corrida","tênis Nike Revolution"),
    ("perfume Natura","perfume Eudora"), ("protetor solar facial","sérum facial vitamina C"),
    ("creatina monohidratada","kit halteres"), ("teclado gamer mecânico","teclado gamer Redragon"),
    ("notebook Lenovo IdeaPad","notebook Acer Aspire"), ("mouse gamer Logitech G203","mouse gamer Attack Shark"),
    ("controle PS5 DualSense","controle Xbox Series"), ("power bank 20000mah","power bank Anker"),
    ("cabo USB C","carregador USB C 65W"), ("cafeteira elétrica","air fryer Electrolux"),
    ("jogo de panelas Tramontina","panela de pressão"), ("secador de cabelo Taiff","secador de cabelo Philips"),
    ("mouse escritório sem fio","mouse Logitech M170"), ("webcam Logitech C920","webcam full HD"),
    ("fone com fio KZ","fone com fio JBL"), ("microfone condensador","microfone USB Fifine"),
    ("caixa de som bluetooth JBL","caixa bluetooth portátil"), ("faca chef Tramontina","faca de cozinha inox"),
    ("barbeador elétrico Philips","barbeador recarregável"), ("boné Adidas","boné esportivo"),
    ("bebedouro para gatos","coleira para cachorro"), ("notebook gamer Nitro","notebook gamer Lenovo LOQ"),
    ("monitor IPS 24","monitor gamer LG"), ("memória RAM DDR5","SSD Kingston NVMe"),
    ("processador Ryzen","placa de vídeo RTX"), ("console PS5","Nintendo Switch OLED"),
    ("smartwatch Amazfit","smartwatch Galaxy Watch"), ("projetor Full HD","projetor Epson"),
    ("smartphone Samsung Galaxy","smartphone Motorola Moto G"), ("tablet Galaxy Tab","tablet Lenovo"),
    ("furadeira Bosch","parafusadeira Makita"), ("cadeira escritório ergonômica","cadeira gamer reclinável"),
    ("robô aspirador Xiaomi","aspirador robô WAP"), ("relógio de pulso Casio","relógio analógico"),
)


def keyword_search(index):
    turn, i = divmod(index,len(NAMES))
    return Search(mode="keyword",term=(TERMS[i],*SPECIFIC[i])[turn%3],by_sales=True,pages=3)


def completed(db):
    return {int(row[0].split(":")[1]) for row in db.execute(
        "SELECT name FROM rotation WHERE name LIKE 'done:%'")}


Market = Literal["shopee", "mercadolivre"]


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    market: Market = "shopee"
    mode: Literal["keyword","category","popular","recommended","campaigns","shops","shop","item"]
    term: str = Field(default="", max_length=70)
    by_sales: bool = False
    _first: int = PrivateAttr(default=1)
    pages: int = Field(default=1, ge=1, le=3)

    @model_validator(mode="after")
    def valid(self):
        self.term = self.term.strip()
        if self.market=="shopee" and self.mode=="keyword" and "by_sales" not in self.model_fields_set:
            self.by_sales = True
        if self.by_sales and (self.market != "shopee" or self.mode not in ("keyword","category","popular")):
            raise ValueError("ordenação")
        if self.market == "mercadolivre" and (self.mode != "keyword" or self.pages != 1):
            raise ValueError("rota")
        if self.mode in ("shop","item"):
            if not lab.identifier(self.term) or self.mode=="item" and self.pages!=1:
                raise ValueError("identificador")
        elif self.mode == "keyword" or self.mode in ("campaigns","shops") and self.term:
            if not re.fullmatch(r"[\w][\w +.,/-]{1,69}", self.term) or not text(self.term):
                raise ValueError("termo")
        elif self.mode == "category":
            if self.term not in {str(i) for i,_ in SAMPLE}:
                raise ValueError("categoria")
        elif self.term:
            raise ValueError("termo")
        return self


ROTATION = tuple(keyword_search(i).term for i in range(3*len(NAMES)))


def automatic_search(step, registry, now):
    """A cada 12 turnos, oito termos, dois TOP e duas rotas complementares."""
    block, offset = divmod(step,12)
    if offset in (0,6):
        return Search(mode="popular",pages=3)
    if offset not in (5,11):
        return keyword_search(block*8 + offset%6-1 + (4 if offset>6 else 0))
    cycle, slot = divmod(block*2 + int(offset==11), 5)
    cat, _ = SAMPLE[cycle % len(SAMPLE)]
    if slot == 0:
        return Search(mode="shops")
    if slot == 1:
        shops = sorted({p.shop_id for p in registry.values()
                        if p.relationship in ("fabricante","loja_oficial","revendedor_autorizado")
                        and p.checked <= now < p.expires})
        if shops:
            return Search(mode="shop", term=shops[cycle % len(shops)])
        return Search(mode="category",term=str(cat),pages=2,by_sales=bool((cycle//len(SAMPLE))%2))
    if slot == 2:
        return Search(mode="campaigns")
    if slot == 3:
        return Search(mode="category",term=str(cat),pages=2,by_sales=True)
    return Search(mode="recommended",pages=2)


def next_search(catalog, registry, now):
    stamp = now.timestamp()
    with catalog.db() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO rotation VALUES('shopee',0)")
        start = db.execute("SELECT step FROM rotation WHERE name='shopee'").fetchone()[0]
        if db.execute("SELECT 1 FROM requests WHERE kind='shopee_pause' AND at>?",(stamp-3600,)).fetchone():
            raise lab.Stop("limite_remoto")
        health = {r[0]:r for r in db.execute("SELECT mode,pause,failures FROM api_health")}
        latest = adaptive.recent(db,stamp)
        cache = {r[0] for r in db.execute("SELECT key FROM routes WHERE stamp>?",(stamp-900,))}
        done = completed(db)
        choices = []
        deferred = False
        # Um erro isolado cede a vez a uma rota saudável. A cada quatro
        # despachos, respeitar a ordem inclusive para modalidades instáveis.
        turn = db.execute("SELECT step FROM rotation WHERE name='turn'").fetchone()
        fair = turn and turn[0]%4==3
        for step in range(start,start+len(ROTATION)*3//2):
            spec = automatic_search(step,registry,now)
            if spec.mode=="keyword" and len(done)<len(ROTATION) and ROTATION.index(spec.term) in done:
                continue
            _,pause,failures = health.get(api_health.mode_of(spec),(None,0,0))
            if pause>stamp:
                continue
            key = adaptive.key(spec)
            prev = latest.get(key,{})
            if prev.get("resume",0)>stamp:
                deferred = True
                continue
            if stamp-prev.get("head",0)<3600:
                spec._first = prev.get("following",1)
            if spec._first==1 and key in cache:
                deferred = True
                continue
            # Após a pausa, apenas a primeira tentativa é sonda (api_health.gate).
            penalty = int(bool(failures and not pause and not fair))
            choices.append((penalty,step,spec))
            if not penalty:
                break
        if choices:
            _,step,spec = min(choices)
            db.execute("UPDATE rotation SET step=? WHERE name='shopee'",(step+1,))
            db.execute("INSERT INTO rotation VALUES('turn',1) ON CONFLICT(name) DO UPDATE SET step=step+1")
            return spec
    raise lab.Stop("aguardando_cache" if deferred else "pausa_modalidade")


def item_lookup(item_id):
    """Consulta individual sempre atualizada, também reutilizável pelo Radar."""
    return Search(mode="item",term=item_id)


def operation(spec):
    term = json.dumps(spec.term,ensure_ascii=False)
    if spec.mode=="campaigns":
        return "shopeeOfferV2",lab.OFFER,"sortType:1"+(",keyword:"+term if spec.term else "")
    if spec.mode=="shops":
        return "shopOfferV2",lab.SHOP,"keyword:"+term if spec.term else "shopType:[1]"
    args = {"popular":"listType:2","recommended":"listType:0", "shop":"shopId:"+spec.term,
            "item":"itemId:"+spec.term,"category":"productCatId:"+spec.term,"keyword":"keyword:"+term}
    sales = ",sortType:2" if spec.by_sales or spec.mode=="popular" else ""
    return "productOfferV2",lab.PRODUCT,args[spec.mode]+sales


def entry(mode,item):
    shops = mode=="shops"
    name = text(item.get("shopName" if shops else "offerName"))
    if not name:
        return None
    r = dict(nome=name,taxa=lab.number(item.get("commissionRate")),
             inicio=lab.number(item.get("periodStartTime")),fim=lab.number(item.get("periodEndTime")))
    if shops:
        key=lab.identifier(item.get("shopId"))
        if not key:
            return None
        return dict(r,id=key,tipo_loja=shop_types(item.get("shopType")),nota=lab.number(item.get("ratingStar")))
    for field in ("categoryId","collectionId","offerType"):
        r[field]=lab.identifier(item.get(field))
    return dict(r,id=digest([name,r["inicio"],r["fim"],r["categoryId"],r["collectionId"],r["offerType"]]))


def environment(*, oauth=False):
    env = dict(os.environ)
    load_dotenv(lab.ROOT / ".env", env, read_only=True)
    if oauth:
        return {k:v for k,v in env.items() if k.startswith("ML_ADMIN_")}
    return {k:v for k,v in env.items() if k.startswith("SHOPEE_API_") or k == "ML_ACCESS_TOKEN"}


def enabled(env):
    if env.get("SHOPEE_API_ENABLED","").lower() != "true":
        return False
    try:
        lab.Client(env)
        return True
    except (lab.Stop, ValueError):
        return False


def reserve(catalog, kind, limit, interval=0):
    now = time.time()
    with catalog.db() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM requests WHERE at<=?", (now-3600,))
        n, previous = db.execute("SELECT count(*),max(at) FROM requests WHERE kind=?", (kind,)).fetchone()
        if kind == "shopee" and db.execute("SELECT 1 FROM requests WHERE kind='shopee_pause'").fetchone():
            raise lab.Stop("limite_remoto")
        if n >= limit or previous and now-previous < interval:
            raise lab.Stop("orcamento")
        db.execute("INSERT INTO requests VALUES(?,?)", (now,kind))


def ml_row(product):
    if not product.is_valid() or not re.fullmatch("MLB[0-9]{1,20}", product.external_id):
        raise ValueError("identidade")
    return product, dict(id=product.external_id, marketplace=product.source, nome=text(product.title),
        preco=product.price, original=product.original_price, categoria=text(product.category) or "Sem categoria",
        origem="ML", fontes=["ML"], decisao="revisao", procedencia="insuficiente", foto=False,
        vendas=product.sold_count, nota=product.rating, vendedor=text(product.seller),
        motivos="marketplace_sem_politica", publicacao="revisao"), "", {}


class Discovery:
    def __init__(self, catalog, env=None, transport=lab.post, feeds=FEEDS, *, validation=False):
        self.catalog, self.env, self.transport, self.feeds = catalog, env or {}, transport, feeds
        self.lock = threading.Lock()
        self.status = {"state":"idle"}
        with catalog.db() as db:
            last = db.execute("""SELECT stamp,mode,summary FROM discovery_log
                WHERE mode IN ('popular','keyword','recommended','item','shop','category')
                AND json_extract(summary,'$.created') IS NOT NULL ORDER BY rowid DESC LIMIT 1""").fetchone()
            if last:
                summary = json.loads(last[2])
                if summary.get("market","shopee")=="shopee":
                    self.status = dict(summary, state="previous", mode=last[1], market="shopee", finished=last[0])
        self.interval = adaptive.number(self.env,"DISCOVERY_SECONDS",30,86400)
        self.budget = adaptive.hourly(self.env)
        self.deadline = None
        self.scheduler = None
        self.next_at = None
        self.stop = threading.Event()
        self.schedule_error = None
        self.validation = validation
        self.attempts = 0
        self.sample_ids = set()
        self.repetitions = 0
        self.observed, self.created, self.changed = set(), set(), set()
        self.sample_reasons = Counter()

    def info(self):
        return dict(self.status, shopee=enabled(self.env), ml=bool(self.env.get("ML_ACCESS_TOKEN")),
                    categories=SAMPLE,health=api_health.health(self.catalog))

    def health(self):
        active = bool(self.scheduler and self.scheduler.is_alive() and not self.stop.is_set())
        limit = self.budget if enabled(self.env) else None
        current = self.status
        return dict(api_health.dashboard(self.catalog,limit,NAMES,completed),
                    interval=self.interval, strategy='adaptive', automatic=active, next_at=self.next_at if active else None,
                    schedule_error=self.schedule_error,
                    running=current if current["state"]=="running" else None)

    def submit(self, spec, *, automatic=False):
        with self.lock:
            if self.status["state"] == "running":
                raise lab.Stop("ocupado")
            if spec.market == "shopee" and not enabled(self.env):
                raise lab.Stop("desativada")
            if spec.market == "mercadolivre" and not self.env.get("ML_ACCESS_TOKEN"):
                raise lab.Stop("desativada")
            if not automatic:
                reserve(self.catalog,"jobs",30,3)
            self.status = dict(state="running", mode=spec.mode, market=spec.market, done=0, total=spec.pages,
                               automatic=automatic, started=int(time.time()), route_mode=api_health.mode_of(spec),
                               term=spec.term if automatic and spec.mode=="keyword" or spec.mode=="category" else None)
            threading.Thread(target=self.run, args=(spec,automatic), daemon=True).start()
            return self.status

    def progress(self, done, total):
        self.status = dict(self.status, done=done, total=total)

    def run(self, spec, automatic=False):
        try:
            result = self.fetch(spec,automatic=automatic)
        except lab.Stop as exc:
            known = {"pausa_modalidade","http_400","http_500","http_502","http_503","http_504","resposta_invalida","orcamento","http_429","limite_remoto","autenticacao","http_401","http_403","acesso",
                     "transporte","graphql_10000","graphql","consolidacao_incompleta"}
            result = dict(state="error", reason=str(exc) if str(exc) in known else "fonte_indisponivel")
        except Exception:
            result = dict(state="error", reason="fonte_indisponivel")
        self.status = dict(result, mode=spec.mode, market=spec.market, finished=int(time.time()))
        if result["state"] in ("error","cached") and spec.market=="shopee":
            with self.catalog.db() as db:
                self.log_query(db,spec,automatic,result["state"],result,int(time.time()))

    @staticmethod
    def log_query(db,spec,automatic,state,result,stamp):
        summary = dict(result,market=spec.market,automatic=automatic,state=state,
                       route_mode=api_health.mode_of(spec),pages=spec.pages)
        if spec.mode=="category" or automatic and spec.mode=="keyword":
            summary["term"]=spec.term
        if spec.market=="shopee" and state in ("done","empty","partial"):
            summary["catalog_size"]=db.execute(
                "SELECT count(*) FROM offers WHERE market='shopee' AND origin='API'").fetchone()[0]
            if automatic and spec.mode=="keyword" and state!="partial":
                if len(completed(db))==len(ROTATION):
                    db.execute("DELETE FROM rotation WHERE name LIKE 'done:%'")
                    db.execute("INSERT INTO rotation VALUES('cycles',1) ON CONFLICT(name) DO UPDATE SET step=step+1")
                db.execute("INSERT OR IGNORE INTO rotation VALUES(?,1)",(f"done:{ROTATION.index(spec.term)}",))
        db.execute("INSERT INTO discovery_log VALUES(?,?,?)",(stamp,spec.mode,encode(summary)))

    def fetch(self, spec, *, automatic=False):
        with adaptive.exclusive(self.catalog):
            return self._fetch(spec,automatic)

    def _fetch(self,spec,automatic):
        route = adaptive.key(spec)
        if spec._first>1:
            route = digest([route,spec._first])
        market = spec.market
        with self.catalog.db() as db:
            pace = adaptive.recent(db,time.time()).get(adaptive.key(spec),{}) if automatic else {}
            cached = db.execute("SELECT ids FROM routes WHERE key=? AND stamp>?", (route,time.time()-900)).fetchone()
        if cached and spec.mode!="item":
            return dict(state="cached", route=route, done=len(json.loads(cached[0])))
        records, skipped, rejected, directory = {}, 0, 0, {}
        listing = spec.mode in ("campaigns","shops")
        conflicts = set()
        warning = None
        seen = set()
        returned = duplicates = off_query = 0
        if market == "mercadolivre":
            reserve(self.catalog,market,20)
            token = self.env["ML_ACCESS_TOKEN"]

            class Header:
                def header(self):
                    return {"Authorization": "Bearer " + token}

            collector = MercadoLivreCollector([spec.term],auth=Header(),allow_refresh=False,limit=20)
            products = collector.collect(budget=Budget(Policy(requests=1,products=20,seconds=20)))
            for p in products:
                if not p.unavailable:
                    records[p.external_id] = ml_row(p)
            skipped = int(collector.partial)
            source = "ML"
        else:
            def send(*args):
                if self.validation and (self.attempts>=60 or self.deadline and time.monotonic()>=self.deadline):
                    raise lab.Stop("orcamento")
                if self.deadline and self.validation:
                    remaining = self.deadline-time.monotonic()
                    if remaining < 1:
                        raise lab.Stop("orcamento")
                    args = (*args[:2],min(args[2],remaining))
                reserve(self.catalog,market,self.budget,client.interval)
                self.attempts += 1
                client.next = time.monotonic() + client.interval + 0.025
                started = time.monotonic()
                try:
                    status,obj,identifier = self.transport(*args)
                    client.request_id = api_health.request_id(obj,identifier)
                    return status,obj,identifier
                finally:
                    client.elapsed = max(1,round((time.monotonic()-started)*1000))
            client = lab.Client(self.env,transport=send)
            op,fields,args = operation(spec)
            items = {}
            collected, evaluated = set(), {}
            more = False
            page_hashes = []
            for page in range(spec._first,spec._first+spec.pages):
                limit = 1 if spec.mode=="item" else 20
                q = f"{{{op}({args},page:{page},limit:{limit}){{nodes{{{fields}}} pageInfo{{hasNextPage}}}}}}"
                try:
                    data = api_health.page_request(self.catalog,client,spec,page,limit,op,q)
                except lab.Stop as exc:
                    if str(exc) in {"http_429","limite_remoto"}:
                        reserve(self.catalog,"shopee_pause",1)
                    if not (items or directory):
                        raise
                    warning = str(exc) if str(exc) in ("graphql_10000","acesso","orcamento","limite_remoto",
                                                       "pausa_modalidade","http_429","transporte") else "pagina_invalida"
                    skipped += 1
                    break
                previous_count = len(seen)+len(directory)
                returned += len(data["nodes"])
                repeated_page = False
                if automatic and data["nodes"] and not listing:
                    page_ids = [lab.identifier(n.get("itemId")) if isinstance(n,dict) else None for n in data["nodes"]]
                    if all(page_ids):
                        fingerprint = digest(sorted(set(page_ids)))
                        repeated_page = spec._first>1 and fingerprint in pace.get("pages_seen",())
                        page_hashes.append(fingerprint)
                for item in data["nodes"]:
                    if listing:
                        r = entry(spec.mode,item) if isinstance(item,dict) else None
                        if r:
                            duplicates += r["id"] in directory
                            directory[r["id"]]=r
                        else:
                            skipped+=1
                        continue
                    key = lab.identifier(item.get("itemId")) if isinstance(item,dict) else None
                    if key:
                        collected.add(key)
                    if (not key or spec.mode=="item" and key!=spec.term
                            or spec.mode=="shop" and lab.identifier(item.get("shopId"))!=spec.term):
                        skipped += 1
                        continue
                    if self.validation:
                        self.repetitions += key in self.sample_ids
                        self.sample_ids.add(key)
                    if spec.mode == "category":
                        ids = item.get("productCatIds")
                        if not isinstance(ids, list) or spec.term not in map(str, ids):
                            skipped += 1
                            continue
                    duplicates += key in seen
                    seen.add(key)
                    prior = items.setdefault(key,item)
                    if any(item.get(k)!=prior.get(k) for k in ("shopId","productName","priceMin","priceMax")):
                        conflicts.add(key)
                self.progress(page-spec._first+1,spec.pages)
                more = bool(data["nodes"] and (data.get("pageInfo") or {}).get("hasNextPage"))
                if repeated_page:
                    warning = "pagina_repetida"
                    break
                if data["nodes"] and previous_count==len(seen)+len(directory):
                    warning = "sem_novos_ids"
                    break
                if not more:
                    break
            registry = curate.load_registry(self.feeds / "procedencia") if items else {}
            now = datetime.fromtimestamp(time.time(), timezone.utc).replace(microsecond=0)
            rows = {}
            for key, item in items.items():
                try:
                    rows[key] = api_row(item, {}, registry=registry, now=now)
                except (ValueError, ArithmeticError, KeyError, TypeError):
                    skipped += 1
                    if self.validation:
                        self.sample_reasons["integridade"] += 1
            with self.catalog.db() as db:
                db.execute("BEGIN")
                existing_rows = {r["id"]: r for r in db.execute(
                    "SELECT id,origin,seller,context FROM offers WHERE market=? AND id IN (SELECT value FROM json_each(?))",
                    (market,encode(list(rows))))}
                history = financial_history(db, rows, now)
                for key,row in rows.items():
                    item = items[key]
                    old = existing_rows.get(key)
                    try:
                        if key in conflicts or old and old["seller"] and old["seller"]!=str(item.get("shopId")):
                            conflicts.add(key)
                            raise ValueError("conflito")
                        if old and old["origin"]=="API":
                            previous = json.loads(old["context"])
                            if previous.get("title") and normalize(previous["title"]) != normalize(row["title"]):
                                conflicts.add(key)
                                raise ValueError("identidade_divergente")
                        record = prepare(row,["API"],now,registry,history,item)
                        evaluated[key] = record[1]
                        category = record[1]["categoria"]
                        if spec.mode=="keyword" and category in (NAMES[0],NAMES[16]):
                            words = normalize(spec.term)
                            if (category == NAMES[16] and any(t in words for t in ("bluetooth","sem fio","wireless"))
                                    or category == NAMES[0] and "com fio" in words):
                                if self.validation:
                                    self.sample_reasons["consulta_incompativel"] += 1
                                off_query += 1
                                continue
                        if (replacement(row["title"]) or category==OUT) and not old:
                            if self.validation:
                                self.sample_reasons["fora_global_ou_peca"] += 1
                            rejected+=1
                            continue
                        records[key] = record
                    except (ValueError,ArithmeticError,KeyError,TypeError):
                        if self.validation:
                            self.sample_reasons["integridade"] += 1
                        skipped += 1
            source = spec.mode if listing else "API"
        now = int(now.timestamp()) if market=="shopee" else int(time.time())
        if market=="shopee" and records:
            curate.prioritize({key:r[1] for key,r in records.items()})
        ids = list(directory if listing else records)
        summary = dict(created=0,updated=0,unchanged=0,reason=warning,returned=returned,duplicates=duplicates,off_query=off_query,done=len(ids),skipped=skipped,irrelevant=rejected,discovered=len(seen),
                       qualified=sum(bool(r[1].get("qualificada")) for r in records.values()),
                       decisions=dict(Counter(r[1]["decisao"] for r in records.values())))
        if market=="shopee" and not listing:
            summary["coverage"] = diagnose(collected, evaluated, records, conflicts)
        with self.catalog.db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = {r[0] for r in db.execute("SELECT id FROM offers WHERE market=? AND id IN (SELECT value FROM json_each(?))",
                                                 (market,encode(ids)))}
            for key,record in records.items():
                changed = self.catalog.save(db,record,now,observation=True)
                summary["created" if key not in existing else "updated" if changed else "unchanged"] += 1
                if self.validation:
                    self.observed.add(key)
                    if key not in existing:
                        self.created.add(key)
                    elif changed:
                        self.changed.add(key)
            summary["discarded"] = rejected + off_query + summary["decisions"].get("rejeitados",0)
            summary["retained"] = len(records)-summary["decisions"].get("rejeitados",0)
            db.executemany("INSERT OR REPLACE INTO hits VALUES(?,?,?)",
                           [(spec.mode,k,now) for k in records if market=="shopee"])
            if market=="shopee":
                db.executemany("DELETE FROM hits WHERE mode='conflict' AND id=?",[(k,) for k in records])
                db.executemany("INSERT OR REPLACE INTO hits VALUES('conflict',?,?)",[(k,now) for k in conflicts])
            if spec.by_sales:
                db.executemany("INSERT OR REPLACE INTO hits VALUES('sold',?,?)",[(k,now) for k in records])
            db.executemany("INSERT OR REPLACE INTO directory VALUES(?,?,?,?)",
                           [(spec.mode,k,now,encode(v)) for k,v in directory.items()])
            state = "partial" if skipped else "done" if returned or market!="shopee" else "empty"
            if automatic and market=="shopee":
                summary["page_hashes"]=page_hashes
                adaptive.feedback(summary,spec,now,pace,directory if listing else seen,page,more)
            self.log_query(db,spec,automatic,state,summary,now)
            db.execute("DELETE FROM routes WHERE stamp<?", (now-86400,))
            if skipped:
                route = digest([route,now])
            db.execute("INSERT OR REPLACE INTO routes VALUES(?,?,?)",(route,now,encode(ids)))
            db.execute("INSERT OR REPLACE INTO sources VALUES(?,?,?)",(source,now,len(ids)))
        return dict(state=state,route=route,**summary)

    def plan(self):
        if self.status["state"]=="running":
            raise lab.Stop("ocupado")
        with self.catalog.db() as db:
            used = db.execute("SELECT count(*) FROM requests WHERE kind='shopee' AND at>?",
                              (time.time()-3600,)).fetchone()[0]
        if used>=self.budget:
            raise lab.Stop("orcamento")
        registry = curate.load_registry(self.feeds / "procedencia")
        return next_search(self.catalog,registry,datetime.now(timezone.utc))

    def automate(self, auth):
        def loop():
            while not self.stop.is_set():
                self.next_at = time.time()+self.interval
                try:
                    spec = self.plan()
                    with auth.connection() as db:
                        auth.log(db,"system","auto_"+spec.mode,"requested")
                    self.submit(spec,automatic=True)
                    self.schedule_error = None
                except lab.Stop as exc:
                    self.schedule_error = str(exc) if str(exc) in (
                        "pausa_modalidade","ocupado","orcamento","desativada","aguardando_cache","limite_remoto") else "indisponivel"
                except (OSError, ValueError, KeyError, TypeError):
                    self.schedule_error = "registro_procedencia"
                    with self.lock:
                        if self.status["state"] != "running":
                            self.status = dict(state="error", reason="registro_procedencia")
                except Exception:
                    self.schedule_error = "agendamento_indisponivel"
                self.stop.wait(max(0,self.next_at-time.time()))
        with self.lock:
            if self.scheduler and self.scheduler.is_alive():
                return
            self.scheduler = threading.Thread(target=loop, daemon=True)
            self.scheduler.start()
