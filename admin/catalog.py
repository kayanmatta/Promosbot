"""Catálogo privado de descoberta. Não abre a fila nem o banco comercial."""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import identity
import matching
from collectors import _shopee_product
from config import Settings
from shopee_curation import evaluate, public_link
from tools import shopee_curate as curate
from utils import normalize
from .reports import text, check

ROOT = Path(__file__).resolve().parent / ".catalog"
FEEDS = ROOT.parent.parent / "feeds"
SORT = ("preco", "vendas", "comissao", "nota", "atualizado")
CFG = Settings(admission_mode="active", require_affiliate=True)


def commercial_view(raw):
    data = json.loads(raw)
    if data.get("procedencia") == "insuficiente" and data.get("decisao") != "rejeitados":
        data.update(decisao="revisao", publicacao="revisao", publicavel=False, qualificada=False)
    return data


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def suggestion_key(r):
    clue = normalize(r.get("modelo") or r.get("pista_textual") or r["nome"])
    return digest([clue, matching.guards(r["nome"]), r.get("categoria"), r.get("condicao")]) if clue else None


def image_url(url):
    if isinstance(url, str) and re.fullmatch(
            r"https://(?:cf\.shopee\.com\.br|(?:[a-z0-9-]+\.){1,2}susercontent\.com)/file/[a-zA-Z0-9_-]{6,160}(?:\.(?:png|jpe?g|webp))?", url):
        return public_link(url, True)
    return ""


def shop_types(value):
    codes = value if isinstance(value,list) else [value]
    return ", ".join(str(v) for v in codes[:8] if re.fullmatch("[0-9]{1,4}",str(v)))


def original_link(row, original=None):
    if row.get("marketplace") != "shopee":
        return None
    key = curate.lab.identifier(row.get("id"))
    shop = curate.lab.identifier(row.get("loja_id"))
    if key and shop:
        if (isinstance(original,str) and curate.lab.original(original,key)
                and re.fullmatch(r"https://(?:www\.)?shopee\.com\.br/(?:product/"+shop+r"/|[\w-]+-i\."+shop+r"\.)"+key+r"/?",original)):
            return original
        return f"https://shopee.com.br/product/{shop}/{key}"


def replacement(title):
    return bool(re.search(r"^(?:termo\s*fusivel|fusivel|motor|ventoinha|puxador|resistencia)\b.*\bair\s*fryer\b",
                          normalize(title.strip())))


def comparable(a,b):
    if any(a.get(k) and b.get(k) and a[k]!=b[k] for k in (
            "condicao","marca","modelo","opcoes","variante","categoria")):
        return False
    first, second = (normalize(r["nome"]) for r in (a,b))
    if replacement(first) or replacement(second):
        return False
    # Geração comum não identifica o modelo. Códigos e opções divergentes vetam a sugestão.
    markers = r"\b(?:rgb|ddr[2-5]|[a-z]{1,6}\d[\w-]{2,}|\d+\s*(?:gb|tb|mhz|hz|ml|v))\b"
    if set(re.findall(markers,first))!=set(re.findall(markers,second)):
        return False
    return (first==second or bool(a.get("modelo") and a["modelo"]==b.get("modelo"))
            or bool(a.get("pista_textual") and a["pista_textual"]==b.get("pista_textual")
                    and not re.fullmatch(r"DDR\d",a["pista_textual"],re.I)))


def upgrade(db):
    db.execute("CREATE INDEX api_origin ON offers(market,origin,atualizado,id)")
    db.execute("""CREATE TABLE hits(mode TEXT,id TEXT,stamp INTEGER,PRIMARY KEY(mode,id))""")
    db.execute("""CREATE TABLE directory(kind TEXT,id TEXT,stamp INTEGER,data TEXT,PRIMARY KEY(kind,id))""")
    db.execute("""CREATE TABLE discovery_log(stamp INTEGER,mode TEXT,summary TEXT)""")
    db.execute("PRAGMA user_version=2")


def variant_digest(row):
    return digest([row.get(k) for k in ("variante", "ids_opcoes", "opcoes", "condicao")])


def financial_history(db, rows, before):
    """Uma leitura por lote, sem exportação, observação em curso ou entrada editorial."""
    subjects = {key: row for key, row in rows.items()
                if row.get("condition", "").lower() == "new"
                and (row.get("model_ids") or row.get("_price_basis") == "sem_variantes")}
    if not subjects:
        return {}
    end = int(before.timestamp())
    result = {}
    for key, stamp, variant, raw in db.execute("""
            SELECT h.id,h.stamp,h.variant,h.data FROM history h
            JOIN offers o ON o.market=h.market AND o.id=h.id AND o.listing=h.listing
            WHERE h.market='shopee' AND o.origin='API'
            AND h.id IN (SELECT value FROM json_each(?))
            AND h.stamp>=? AND h.stamp<? AND h.stamp>0
            AND json_extract(h.data,'$.origem')='API'
            AND json_extract(h.data,'$.preco_vinculado')=1
            AND json_extract(h.data,'$.vetos')=''
            AND json_extract(h.data,'$.loja_id')=o.seller""",
            (encode(list(subjects)), end - 30*86400, end)):
        old, row = json.loads(raw), subjects[key]
        shape = "variante_especifica" if row.get("model_ids") else "sem_variantes"
        price = old.get("preco")
        if (old.get("id") != key or variant_digest(old) != variant
                or old.get("condicao") != "novo_declarado" or old.get("moeda") != "BRL"
                or old.get("fonte_condicao") != "documento" or old.get("fonte_opcao") != "documento"
                or not re.fullmatch("[a-f0-9]{64}", str(old.get("prova_documental")))
                or old.get("tipo_preco") != shape or old.get("decisao") == "rejeitados"
                or old.get("nome") != text(row["title"], 2048)
                or old.get("loja_id") != row.get("_shop_id")
                or old.get("ids_opcoes") != row.get("model_ids", "")
                or old.get("opcoes") != row.get("model_names", "")
                or type(price) not in (float, int) or not 0 < price == old.get("maximo")):
            continue
        samples = result.setdefault(curate.key_for(row), {})
        instant = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
        # Revisões no mesmo instante contam uma vez. Divergência invalida o instante.
        if samples.setdefault(instant, price) != price:
            samples[instant] = None
    return result


def prepare(row, origins, now, registry, observations, item=None):
    key = curate.lab.identifier(row.get("itemid"))
    p = _shopee_product(row, [], 0)
    if not key or not p:
        raise ValueError("anuncio")
    result = evaluate(row, CFG, now, observations.get(curate.key_for(row), {}), item, registry=registry)
    if item:
        result["qualificada"] = bool(result["publicavel"] and result["oportunidade"]=="evidencia_favoravel"
                                  and result["preco_vinculado"] and result["procedencia"]=="verificavel"
                                  and result["condicao"]=="novo_declarado" and not result["vetos"])
    # Uma consulta de descoberta não equivale à etapa refresh da curadoria.
    if result["publicavel"]:
        result.update(publicavel=False, decisao="revisao", publicacao="revisao",
                      motivos="aguarda_revalidacao " + result["motivos"])
    image = image_url(result.pop("imagem"))
    link = result.pop("link")
    shop = re.search(r"(?:/product/|-i\.)(\d+)[/.]" + key + r"/?$", link)
    result.update(loja_id=shop[1] if shop else None, fontes=origins,
                  comissao=curate.lab.number(item.get("commission")) if item else None,
                  taxa=curate.lab.number(item.get("commissionRate")) if item else None,
                  original=p.original_price, opcoes=text(row.get("model_names"), 2048),
                  ids_opcoes=text(row.get("model_ids"), 2048), categoria_fonte=text(p.category),
                  categoria_id=p.source_category_id)
    for k, v in result.items():
        if isinstance(v, str):
            result[k] = text(v, 2048)
    result["foto"] = bool(image)
    if item:
        discount = curate.lab.number(item.get("priceDiscountRate"))
        result["desconto"] = discount if discount is not None and 0 <= discount <= 100 else None
        proof = registry.get(key)
        if proof and row.get("_document") == proof.digest:
            result["prova_documental"] = proof.digest
        if proof and result["procedencia"]=="verificavel" and not result.get("marca"):
            result["marca"] = text(proof.brand)
        if result.get("nota")==0:
            result["nota"]=None
        result.update(tipo_loja=shop_types(item.get("shopType")),
                      inicio=curate.lab.number(item.get("periodStartTime")),
                      fim=curate.lab.number(item.get("periodEndTime")))
    # Guardar só o contexto necessário ao cruzamento posterior, nunca links privados.
    context = {k: v for k, v in row.items() if k in (
        "_document", "_price_basis",
        "itemid", "title", "model_ids", "model_names", "condition", "shop_name", "shop_rating",
        "brand", "model", "gtin", "mpn", "global_item_attributes", "description",
        "global_category1", "global_category2", "global_category3", "global_catid1", "global_catid2", "global_catid3"
    ) and v and len(v) <= 8192 and text(v)}
    if item and curate.lab.original(link,key):
        context["anuncio"]=link
    return p, result, image, context


class Catalog:
    def __init__(self, root=ROOT):
        root.mkdir(mode=0o700, exist_ok=True)
        check(root)
        self.path = root / "discovery.sqlite"
        if self.path.is_symlink():
            raise ValueError("arquivo")
        if self.path.exists():
            check(self.path)
        with self.db() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, 4):
                raise ValueError("schema")
            if version < 4:
                db.execute("BEGIN IMMEDIATE")
            if not version:
                identity.schema(db)
                matching.schema(db, 0)
                db.execute("""CREATE TABLE offers(
                    market TEXT, id TEXT, listing INTEGER REFERENCES listings(id), canonical TEXT,
                    seller TEXT, variant TEXT, category TEXT, state TEXT, origin TEXT, provenance TEXT,
                    preco REAL, vendas INTEGER, comissao REAL, nota REAL, atualizado INTEGER,
                    search TEXT, suggestion TEXT, photo TEXT, context TEXT, data TEXT, revision TEXT,
                    PRIMARY KEY(market,id))""")
                for col in (*SORT, "category", "state", "canonical", "suggestion", "provenance"):
                    db.execute(f"CREATE INDEX by_{col} ON offers(market,{col},id)")
                db.execute("""CREATE TABLE history(market TEXT,id TEXT,stamp INTEGER,revision TEXT,
                    listing INTEGER,variant TEXT,data TEXT,PRIMARY KEY(market,id,stamp,revision))""")
                db.execute("CREATE TABLE requests(at REAL, kind TEXT)")
                db.execute("CREATE INDEX recent ON requests(at)")
                db.execute("CREATE TABLE routes(key TEXT PRIMARY KEY,stamp INTEGER,ids TEXT)")
                db.execute("CREATE TABLE sources(name TEXT PRIMARY KEY,stamp INTEGER,amount INTEGER)")
                db.execute("PRAGMA user_version=1")
            if version < 2:
                upgrade(db)
            if version < 3:
                if db.execute("SELECT 1 FROM offers WHERE origin='CSV' UNION ALL SELECT 1 FROM sources WHERE name='CSV' LIMIT 1").fetchone():
                    raise ValueError("Execute admin.migrate_api_only antes de abrir o catálogo legado")
                db.execute("CREATE INDEX IF NOT EXISTS by_photo ON offers(market,seller,preco,photo) WHERE photo<>''")
                db.execute("PRAGMA user_version=3")
            if version < 4:
                from .api_health import schema
                schema(db)
                db.execute("PRAGMA user_version=4")
            db.commit()
            db.execute("PRAGMA journal_mode=WAL")
        self.path.chmod(0o600)

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            with conn:
                yield conn
        finally:
            conn.close()

    def save(self, db, record, stamp, *, observation=False):
        p, r, img, context = record
        market, key = p.source, p.external_id
        if market=="shopee" and r["origem"]!="API":
            raise ValueError("somente API")
        before = db.execute("SELECT revision,atualizado,origin FROM offers WHERE market=? AND id=?", (market,key)).fetchone()
        data = encode(r)
        revision = digest([data, img, context])
        if before:
            if before["atualizado"] > stamp and not (before["origin"] == "CSV" and r["origem"].startswith("API")):
                return False
            if before["revision"] == revision:
                if before["atualizado"] < stamp:
                    if observation and market=="shopee":
                        db.execute("""INSERT OR IGNORE INTO history
                                   SELECT market,id,?,revision,listing,variant,data FROM offers WHERE market=? AND id=?""",
                                   (stamp,market,key))
                    db.execute("UPDATE offers SET atualizado=? WHERE market=? AND id=?", (stamp,market,key))
                return False
        listing = identity.resolve(db, p)
        self.write_revision(db, market, key, r, stamp, img, context, revision, listing, data)
        return True

    def write_revision(self, db, market, key, r, stamp, img, context, revision, listing=None, data=None):
        # Rascunhos manuais ainda não têm identidade canônica ou preço verificável.
        listing_id = listing.id if listing else None
        canonical = listing.canonical_id if listing else None
        if data is None:
            data = encode(r)
        variant = variant_digest(r)
        search = normalize(" ".join(str(r.get(k) or "") for k in (
            "id","nome","marca","modelo","pista_textual","loja_id","vendedor","ids_opcoes","opcoes")))
        suggestion = suggestion_key(r) if listing else None
        db.execute("""INSERT OR REPLACE INTO offers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (market, key, listing_id, canonical, r.get("loja_id"), variant, r["categoria"],
                    r["decisao"], r["origem"], r["procedencia"], r["preco"], r.get("vendas"), r.get("comissao"),
                    r.get("nota"), stamp, search, suggestion, img, encode(context), data, revision))
        db.execute("INSERT OR IGNORE INTO history VALUES(?,?,?,?,?,?,?)",
                   (market,key,stamp,revision,listing_id,variant,data))

    def page(self, market, page=1, size=12, search="", category="", state="", provenance="",
             minimum=None, maximum=None, sales=None, rating=None, commission=None,
             sort=None, descending=True, route="", view="recent", brand="", shop_type=""):
        sort = sort or ("vendas" if view=="popular" else "atualizado")
        if sort not in (*SORT,"desconto") or not 1 <= size <= 48 or not 1 <= page <= 150000:
            raise ValueError("pagina")
        clauses, args = ["market=?", "origin<>'manual'"], [market]
        category_scope = "market=? AND origin<>'manual'"
        if market=="shopee":
            active = """origin='API' AND state<>'rejeitados' AND provenance<>'contraditoria'
                        AND category<>'Fora do catálogo' AND is_part(json_extract(data,'$.nome'))=0"""
            if view=="audit":
                active = "origin='API' AND (state='rejeitados' OR provenance='contraditoria')"
            clauses.append(active)
            category_scope += " AND " + active
            if view!="audit":
                clauses.append("id NOT IN (SELECT id FROM hits WHERE mode='conflict')")
            if view=="popular":
                clauses.append("id IN (SELECT id FROM hits WHERE mode IN ('popular','category','sold','recommended','keyword','shop','item') AND stamp>=?)")
                args.append(int(time.time())-86400)
            elif view=="validation":
                clauses.append("(state IN ('candidato','revisao','monitorar') OR provenance='insuficiente')")
            elif view=="qualified":
                clauses.append("""state NOT IN ('rejeitados') AND provenance='verificavel'
                    AND json_extract(data,'$.admissao')='APPROVED'
                    AND json_extract(data,'$.oportunidade')='evidencia_favoravel'
                    AND json_extract(data,'$.qualificada')=1
                    AND json_extract(data,'$.preco_vinculado')=1
                    AND json_extract(data,'$.fim')>? AND atualizado>=?""")
                args.extend([int(time.time()),int(time.time())-900])
        decision = "CASE WHEN provenance='insuficiente' THEN 'revisao' ELSE state END="
        for column, value in (("category=", category), (decision, state), ("provenance=", provenance),
                              ("preco>=", minimum), ("preco<=", maximum), ("vendas>=", sales),
                              ("nota>=", rating), ("comissao>=", commission)):
            if value is not None and value != "":
                clauses.append(column + "?")
                args.append(value)
        if brand.strip():
            clauses.append("norm(json_extract(data,'$.marca'))=?")
            args.append(normalize(brand.strip()))
        if shop_type:
            clauses.append("instr(','||replace(json_extract(data,'$.tipo_loja'),' ','')||',', ','||?||',')>0")
            args.append(shop_type)
        for term in normalize(search).split()[:10]:
            clauses.append("instr(search,?)>0")
            args.append(term)
        if route:
            clauses.append("id IN (SELECT value FROM routes,json_each(routes.ids) WHERE routes.key=?)")
            args.append(route)
        where = " AND ".join(clauses)
        numeric = "CAST(json_extract(data,'$.desconto') AS REAL)" if sort=="desconto" else sort
        order = numeric + (" DESC NULLS LAST,id DESC" if descending else " ASC NULLS LAST,id ASC")
        if sort=="preco":
            direction = "DESC" if descending else "ASC"
            order = f"preco {direction} NULLS LAST,coalesce(json_extract(data,'$.maximo'),preco) {direction},id"
        with self.db() as db:
            db.create_function("norm",1,lambda value:normalize(value or ""),deterministic=True)
            db.create_function("is_part",1,replacement,deterministic=True)
            db.execute("BEGIN")
            total = db.execute("SELECT count(*) FROM offers WHERE " + where, args).fetchone()[0]
            items = db.execute(f"""SELECT data,atualizado,EXISTS(
                SELECT 1 FROM offers b WHERE b.market=offers.market AND b.id<>offers.id
                AND b.seller=offers.seller AND b.preco=offers.preco AND b.origin='API'
                AND ((b.photo<>'' AND b.photo=offers.photo) OR
                     (b.variant=offers.variant AND b.suggestion=offers.suggestion AND
                      json_extract(b.data,'$.nome')=json_extract(offers.data,'$.nome') AND
                      json_extract(b.data,'$.maximo') IS json_extract(offers.data,'$.maximo')))) AS possible FROM offers WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?""",
                               [*args,size,(page-1)*size])
            return dict(total=total, itens=[dict(commercial_view(r[0]), atualizado=r[1],duplicacao_possivel=bool(r[2])) for r in items],
                        categorias=[r[0] for r in db.execute(
                            f"SELECT DISTINCT category FROM offers WHERE {category_scope} ORDER BY category", (market,))],
                        fontes=[dict(r) for r in db.execute("SELECT * FROM sources ORDER BY name")])

    def directory(self, kind, page, size, route=""):
        where, args = "kind=?", [kind]
        if route:
            where += " AND id IN (SELECT value FROM routes,json_each(routes.ids) WHERE routes.key=?)"
            args.append(route)
        with self.db() as db:
            total = db.execute("SELECT count(*) FROM directory WHERE "+where,args).fetchone()[0]
            rows = db.execute("SELECT data,stamp FROM directory WHERE "+where+
                              " ORDER BY stamp DESC,id LIMIT ? OFFSET ?",[*args,size,(page-1)*size])
            return dict(total=total,itens=[dict(json.loads(r[0]),atualizado=r[1]) for r in rows],
                        categorias=[],fontes=[dict(r) for r in db.execute("SELECT * FROM sources")])

    def detail(self, market, key):
        with self.db() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM offers WHERE market=? AND id=? AND origin<>'manual'", (market,key)).fetchone()
            if not row:
                return None
            current = commercial_view(row["data"])
            found = []
            profile = json.loads(db.execute("SELECT profile FROM canonical_products WHERE id=?",
                                            (row["canonical"],)).fetchone()[0])
            strong = matching.evidence(profile)[1] == "alta"
            # Duas buscas indexadas evitam varrer todo o marketplace com OR.
            candidates = {}
            for field in ("canonical", "suggestion"):
                for match in db.execute(f"""SELECT id,canonical,data,variant FROM offers
                        WHERE market=? AND {field}=? AND state<>'rejeitados' AND provenance<>'contraditoria' AND id NOT IN (SELECT id FROM hits WHERE mode='conflict') AND id<>? AND (?=0 OR origin='API') ORDER BY id LIMIT 12""",
                        (market,row[field],key,row["origin"]=="API")):
                    candidates[match["id"]] = match
            for other in candidates.values():
                candidate = json.loads(other["data"])
                confirmed = (strong and row["canonical"] == other["canonical"]
                             and row["variant"] == other["variant"] and current.get("preco_vinculado")
                             and candidate.get("preco_vinculado") and current.get("condicao") == "novo_declarado")
                if not comparable(current,candidate):
                    continue
                found.append(dict(id=other["id"], nome=candidate["nome"], confirmado=bool(confirmed),
                                  vendedor=candidate.get("vendedor"),preco=candidate.get("preco"),
                                  maximo=candidate.get("maximo"),origem=candidate["origem"]))
                if len(found) == 4:
                    break
            observations = db.execute("""SELECT stamp,json_extract(data,'$.preco') AS preco,
                json_extract(data,'$.maximo') AS maximo,json_extract(data,'$.preco_vinculado') AS vinculado
                FROM history WHERE market=? AND id=? AND listing=? AND variant=?
                AND json_extract(data,'$.origem')='API' AND json_extract(data,'$.loja_id')=?
                ORDER BY stamp DESC LIMIT 10""",(market,key,row["listing"],row["variant"],row["seller"]))
            history = db.execute("""SELECT stamp,json_extract(data,'$.preco') AS preco,
                json_extract(data,'$.decisao') AS estado FROM history
                WHERE market=? AND id=? AND listing=? AND variant=?
                AND (market!='shopee' OR (json_extract(data,'$.preco_vinculado')=1
                AND json_extract(data,'$.origem') IN ('API','API+CSV')
                AND json_extract(data,'$.loja_id')=? AND json_extract(data,'$.vetos')=''
                AND json_extract(data,'$.preco')>0 AND stamp>0))
                ORDER BY stamp DESC LIMIT 10""",
                (market,key,row["listing"],row["variant"],row["seller"]))
            return dict(current, atualizado=row["atualizado"], semelhantes=found,
                        link=original_link(current,json.loads(row["context"]).get("anuncio")),
                        historico=[dict(h) for h in history], observacoes=[dict(o) for o in observations])
