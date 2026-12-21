import json
import secrets
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
import pyotp
from pydantic import ValidationError

from admin.auth import Auth
from admin.catalog import Catalog, prepare, image_url, comparable, original_link
from admin.discovery import Discovery, Search, reserve, lab, operation
from admin.server import create_app, ORIGIN
from shopee_curation import api_row


def offer(key=42, **changes):
    return dict(itemId=key, shopId=7, shopName="Loja", productName="Panela inox 20cm",
                productLink=f"https://shopee.com.br/product/7/{key}", priceMin="100", priceMax="100",
                imageUrl="https://cf.shopee.com.br/file/test-image", ratingStar="4.9",
                offerLink="https://s.shopee.com.br/ABC", sales=500, commission="4.5") | changes


def record(key=42, **changes):
    item = offer(key, **changes)
    row = dict(api_row(item, {}), condition="New", model_ids="12", model_names="Panela inox 20cm")
    return prepare(row,["API"],datetime.now(timezone.utc),{}, {},item)


ENV = dict(SHOPEE_API_ENABLED="true",SHOPEE_API_APP_ID="123",SHOPEE_API_SECRET=secrets.token_hex(10))


def response(items, more=False):
    return 200, {"data":{"productOfferV2":{"nodes":items,"pageInfo":{"hasNextPage":more}}}}, None


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Catalog(self.root)

    def test_reopen_history_and_order(self):
        with self.db.db() as db:
            a = record()
            self.assertTrue(self.db.save(db,a,10))
            self.assertFalse(self.db.save(db,a,11))
            self.assertTrue(self.db.save(db,record(priceMin=80,priceMax=80),12))
            self.assertFalse(self.db.save(db,a,9))
        reopened = Catalog(self.root)
        self.assertEqual(reopened.page("shopee")["total"],1)
        self.assertEqual([h["preco"] for h in reopened.detail("shopee","42")["historico"]],[80,100])
        with reopened.db() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],4)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_future_version_untouched(self):
        with self.db.db() as db:
            db.execute("PRAGMA user_version=5")
        with self.assertRaises(ValueError):
            Catalog(self.root)
        with self.db.db() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],5)

    def test_atomic_batch(self):
        with self.assertRaises(sqlite3.IntegrityError), self.db.db() as db:
            self.db.save(db,record(),1)
            db.execute("INSERT INTO offers SELECT * FROM offers")
        self.assertEqual(self.db.page("shopee")["total"],0)

    def test_upgrade_preserves_offers_and_history_and_rolls_back(self):
        with self.db.db() as db:
            self.db.save(db,record(),1)
            for table in ("hits","directory","discovery_log"):
                db.execute("DROP TABLE "+table)
            db.execute("DROP INDEX api_origin")
            db.execute("PRAGMA user_version=1")
        def failed(db):
            db.execute("CREATE TABLE interrupted(id INTEGER)")
            raise ValueError("interrupted")
        with patch("admin.catalog.upgrade",failed),self.assertRaises(ValueError):
            Catalog(self.root)
        with self.db.db() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],1)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='interrupted'").fetchone())
        updated=Catalog(self.root)
        self.assertEqual(len(updated.detail("shopee","42")["historico"]),1)

    def test_automatic_routes_prioritize_verified_sellers_without_inheriting_proof(self):
        from datetime import timedelta
        from admin.discovery import automatic_search
        now=datetime.now(timezone.utc)
        proof=Mock(relationship="loja_oficial",shop_id="7",checked=now,expires=now+timedelta(days=1))
        routes=[automatic_search(i,{"42":proof},now) for i in range(36)]
        self.assertEqual(routes[11].term,"7")
        self.assertEqual(operation(routes[5])[2],"shopType:[1]")
        self.assertEqual({r.mode for r in routes},{"shops","shop","category","campaigns","keyword","popular","recommended"})
        self.assertEqual(automatic_search(11,{"42":proof},proof.expires).mode,"category")
        proof.relationship="revogado"
        self.assertEqual(automatic_search(11,{"42":proof},now).mode,"category")

    def test_mixed_only_in_archive_and_clean_refresh(self):
        with self.assertRaises(ValidationError):
            Search(mode="local")
        with self.db.db() as db:
            r = record()
            self.db.save(db,r,1)
            db.execute("UPDATE offers SET origin='API+CSV'")
            self.db.save(db,record(43),1)
        self.assertEqual(self.db.page("shopee",view="recent")["total"],1)
        self.assertEqual(self.db.detail("shopee","43")["semelhantes"],[])
        service=Discovery(self.db,ENV,Mock(return_value=response([offer()])),self.root)
        with patch("admin.discovery.reserve"):
            self.assertEqual(service.fetch(Search(mode="item",term="42"))["done"],1)
        fresh=self.db.detail("shopee","42")
        self.assertEqual(fresh["fontes"],["API"])
        self.assertFalse(fresh["ids_opcoes"])
        self.assertNotEqual(fresh["condicao"],"novo_declarado")
        with self.db.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM history WHERE id='42'").fetchone()[0],2)

    def test_promotion_diagnostic_does_not_print_values(self):
        import io
        from contextlib import redirect_stdout
        from admin.validate_promotions import run
        def transport(body, *args):
            if b"shopeeOfferV2" in body:
                return 200,{"data":{"shopeeOfferV2":{"nodes":[dict(offerName="private",offerLink="hidden")]}}},None
            return response([])
        client=lab.Client(ENV,20,transport)
        with patch.object(lab.time,"sleep"),redirect_stdout(io.StringIO()) as output:
            run(client,"7")
        self.assertLessEqual(client.count,20)
        self.assertIn("ofertas_afiliado 1",output.getvalue())
        self.assertNotIn("private",output.getvalue())
        self.assertNotIn("hidden",output.getvalue())

    def test_graphql_no_archive_fallback(self):
        error=(200,{"errors":[{"message":"sensitive","extensions":{"code":10000}}]},None)
        service=Discovery(self.db,ENV,Mock(return_value=error),self.root)
        with patch("admin.discovery.reserve"):
            service.run(Search(mode="keyword",term="JBL Tune"))
            self.assertFalse(hasattr(self.db,"ingest"))
        self.assertEqual(service.status["reason"],"graphql_10000")
        self.assertNotIn("sensitive",str(service.status))
        self.assertEqual(service.transport.call_count,1)

    def test_strict_category_and_partial_graphql_page(self):
        api=Mock(side_effect=[response([offer(productCatIds=[100578]),offer(44,productCatIds=[1])],True),
                              (200,{"errors":[{"extensions":{"code":10000}}]},None)])
        service=Discovery(self.db,ENV,api,self.root)
        with patch("admin.discovery.reserve"):
            result=service.fetch(Search(mode="category",term="100578",pages=2))
        self.assertEqual((result["state"],result["reason"],result["done"]),("partial","graphql_10000",1))
        self.assertIn("page:2",api.call_args.args[0].decode())

    def test_sections_and_price_order(self):
        with self.db.db() as db:
            for i,price in enumerate([100,9,21,9],1):
                r=record(i,priceMin=price,priceMax=price)
                if i==4:
                    r[1]["decisao"]="rejeitados"
                self.db.save(db,r,1)
        self.assertEqual(self.db.page("shopee")["total"],3)
        for desc,expected in ((False,[9,21,100]),(True,[100,21,9])):
            rows=self.db.page("shopee",view="recent",sort="preco",descending=desc)["itens"]
            self.assertEqual([r["preco"] for r in rows],expected)
        self.assertEqual(self.db.page("shopee",view="qualified")["total"],0)

    def test_popular_order_before_pagination_filters_and_possible_duplicate(self):
        import time
        with self.db.db() as db:
            for key,sales,discount in ((1,0,"10"),(2,None,None),(3,500,"2"),(4,20,"54")):
                r=record(key,sales=sales,priceDiscountRate=discount,shopType=[1,3])
                if key==3:
                    r[1]["marca"]="Marca declarada"
                self.db.save(db,r,2)
                db.execute("INSERT INTO hits VALUES('popular',?,?)",(str(key),int(time.time())))
        def values(field,**kw):
            return [r[field] for page in (1,2) for r in self.db.page("shopee",size=2,page=page,view="popular",**kw)["itens"]]
        self.assertEqual(values("vendas"),[500,20,0,None])
        self.assertEqual(values("vendas",descending=False),[0,20,500,None])
        self.assertEqual(values("desconto",sort="desconto"),[54,10,2,None])
        self.assertEqual(values("id",brand="marca declarada",shop_type="3"),["3"])
        self.assertEqual(values("id",shop_type="13"),[])
        self.assertTrue(all(values("duplicacao_possivel")))
        self.assertEqual(len(set(values("id"))),4)

    def test_36_routes(self):
        from admin.discovery import keyword_search
        queries=[keyword_search(i) for i in range(108)]
        self.assertEqual(len({s.term for s in queries}),108)
        self.assertTrue(all("sortType:2" in operation(s)[2] and s.pages==3 for s in queries))
        self.assertIn("listType:2,sortType:2",operation(Search(mode="popular"))[2])

    def test_headphone_context_and_unverified_brand(self):
        service=Discovery(self.db,ENV,Mock(return_value=response([
            offer(100,productName="Fone Bluetooth sem fio Corrida Academia compatível JBL",shopName="JBL Baterias"),
            offer(101,productName="Fone com fio para academia"),
            offer(102,productName="Ponteiras para fone Bluetooth"),
        ])),self.root)
        result=service.fetch(Search(mode="keyword",term="fone bluetooth"))
        self.assertEqual(result["off_query"],1)
        self.assertEqual(result["irrelevant"],1)
        r=self.db.detail("shopee","100")
        self.assertEqual(r["categoria"],"Fones sem fio")
        self.assertFalse(r["marca"])
        self.assertEqual(r["procedencia"],"insuficiente")
        self.assertFalse(r["publicavel"])

    def test_empty_not_failure_and_preserves_prior_rows(self):
        service=Discovery(self.db,ENV,Mock(side_effect=[response([offer()]),response([]),
                          (200,{"errors":[{"extensions":{"code":10000}}]},None)]),self.root)
        with patch("admin.discovery.reserve"):
            for term,state in (("panela","done"),("mouse","empty"),("fone","error")):
                service.run(Search(mode="keyword",term=term))
                self.assertEqual(service.status["state"],state)
        self.assertEqual(self.db.page("shopee")["total"],1)

    def test_mixed_product_types(self):
        parts=["Termofusivel 127v P/ Airfryer Electrolux","Motor 127v P/ Airfryer Electrolux",
               "Puxador Air Fryer","Ventoinha da Resistência P/ Airfryer","Fusível 16a P/ Airfryer"]
        items=[offer(i+1,productName=name) for i,name in enumerate(parts)]+[offer()]
        d=Discovery(self.db,ENV,Mock(return_value=response(items)),self.root)
        result=d.fetch(Search(mode="popular"))
        self.assertEqual(result["irrelevant"],5)
        self.assertEqual(self.db.page("shopee",view="popular")["total"],1)

    def test_original_and_equivalent_constraints(self):
        with self.db.db() as db:
            self.db.save(db,record(),1)
            self.db.save(db,record(43),1)
        item=self.db.detail("shopee","42")
        self.assertEqual(item["link"],offer()["productLink"])
        self.assertEqual(original_link(item,"https://evil.invalid/product/7/42"),item["link"])
        self.assertEqual(item["semelhantes"][0]["preco"],100)
        self.assertFalse(comparable(dict(nome="Kingston DDR5 16GB RGB",pista_textual="DDR5"),
                                    dict(nome="Kingston DDR5 16GB",pista_textual="DDR5")))

    def test_shop_campaign_directory_and_cache(self):
        for mode,operation_name,node in (
            ("campaigns","shopeeOfferV2",dict(offerName="Audio",categoryId=123,offerLink="private")),
            ("shops","shopOfferV2",dict(shopName="Loja",shopId=7,shopType=[1]))):
            transport=Mock(return_value=(200,{"data":{operation_name:{"nodes":[node,node]}}},None))
            service=Discovery(self.db,ENV,transport,self.root)
            spec=Search(mode=mode)
            with patch("admin.discovery.reserve"):
                self.assertEqual(service.fetch(spec)["done"],1)
                self.assertEqual(service.fetch(spec)["state"],"cached")
            result=self.db.directory(mode,1,10)
            self.assertEqual(result["total"],1)
            self.assertNotIn("private",json.dumps(result))
            self.assertEqual(transport.call_count,1)
        self.assertEqual(self.db.page("shopee")["total"],0)

    def test_id_query_strict_and_no_cached_revalidation(self):
        for mode in ("shop","item"):
            self.assertIn("Id:42",operation(Search(mode=mode,term="42"))[2])
            with self.assertRaises(ValidationError):
                Search(mode=mode,term="42,sortType:2")
        service=Discovery(self.db,ENV,Mock(side_effect=[response([offer()]),response([offer(43)])]),self.root)
        spec=Search(mode="item",term="42")
        with patch("admin.discovery.reserve"):
            self.assertEqual(service.fetch(spec)["done"],1)
            self.assertEqual(service.fetch(spec)["skipped"],1)
        self.assertEqual(service.transport.call_count,2)

    def test_filters_and_nulls(self):
        with self.db.db() as db:
            self.db.save(db,record(43, sales=None,commission=None),1)
            self.db.save(db,record(),1)
        a = self.db.page("shopee",size=1,sort="vendas",descending=False)["itens"][0]
        self.assertEqual(a["id"],"42")
        b = self.db.page("shopee",size=1,page=2,sort="vendas",descending=False)["itens"][0]
        self.assertIsNone(b["vendas"])
        self.assertIsNone(b["comissao"])
        self.assertEqual(self.db.page("shopee",search="inox 42",category=a["categoria"],state=a["decisao"],
            minimum=99,maximum=101,sales=100,rating=4,commission=4,provenance="insuficiente")["total"],1)
        self.assertEqual(self.db.page("shopee",minimum=120)["total"],0)
        self.assertEqual(self.db.page("mercadolivre")["total"],0)
        self.assertEqual(self.db.page("shopee",search="' OR 1=1")["total"],0)
        with self.assertRaises(ValueError):
            self.db.page("shopee",sort="id;drop table")

    def test_suggestions_never_merge_variants(self):
        with self.db.db() as db:
            self.db.save(db,record(),1)
            self.db.save(db,record(43),1)
            self.db.save(db,record(44,productName="Panela inox 25cm"),1)
        found = self.db.detail("shopee","42")["semelhantes"]
        self.assertEqual([r["id"] for r in found],["43"])
        self.assertFalse(found[0]["confirmado"])

    def test_safe_images(self):
        self.assertTrue(image_url(offer()["imageUrl"]))
        for url in ("http://cf.shopee.com.br/file/123456","https://127.0.0.1/file/123456",
                    "https://cf.shopee.com.br.evil.org/file/123456","https://user@cf.shopee.com.br/file/123456",
                    offer()["imageUrl"]+"?secret=123",offer()["imageUrl"]+"/../file"):
            self.assertFalse(image_url(url))

    def test_no_import_and_no_legacy_approval(self):
        r = record(productName="Console Playstation 4")
        self.assertEqual(r[1]["decisao"],"rejeitados")
        self.assertIn("tecnologia_ultrapassada",r[1]["vetos"])
        r[1]["origem"]="CSV"
        with self.db.db() as db,self.assertRaises(ValueError):
            self.db.save(db,r,1)

    def test_backup_rehearsal_rollback_and_api_preservation(self):
        from admin.migrate_api_only import migrate
        with self.db.db() as db:
            self.db.save(db,record(),1)
            self.db.save(db,record(43),1)
            db.execute("UPDATE offers SET origin='CSV' WHERE id='43'")
            db.execute("""UPDATE history SET data=json_set(data,'$.origem','CSV') WHERE id='43'""")
            db.execute("PRAGMA user_version=2")
        self.assertEqual(migrate(self.db.path)[0],(1,1,1,1))
        with self.db.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM offers").fetchone()[0],2)
            from admin.migrate_api_only import upgrade
            with self.assertRaises(ValueError), db, patch("admin.migrate_api_only.verify",side_effect=ValueError):
                db.execute("BEGIN IMMEDIATE")
                upgrade(db)
            self.assertEqual(db.execute("SELECT count(*) FROM history").fetchone()[0],2)
        self.assertEqual(migrate(self.db.path,True)[0],(1,1,1,1))
        with self.db.db() as db:
            self.assertEqual(db.execute("SELECT id FROM offers").fetchone()[0],"42")
            self.assertEqual(db.execute("SELECT count(*) FROM listings").fetchone()[0],1)
        backup=sqlite3.connect(self.root/"restore-m221.sqlite")
        self.addCleanup(backup.close)
        self.assertEqual(backup.execute("SELECT count(*) FROM offers").fetchone()[0],2)

    def test_query_cache_and_dedup(self):
        transport = Mock(side_effect=[response([offer()], True), response([offer(),offer(43)])])
        service = Discovery(self.db,ENV,transport,self.root)
        spec = Search(mode="keyword",term="panela",pages=3)
        result = service.fetch(spec)
        self.assertEqual(result["done"],2)
        self.assertEqual(service.fetch(spec)["state"],"cached")
        self.assertEqual(transport.call_count,2)
        self.assertEqual(self.db.page("shopee",route=result["route"])["total"],2)
        self.assertNotIn(ENV["SHOPEE_API_SECRET"],json.dumps(service.info()))

    def test_contradiction_suspends_until_consistent_api_response(self):
        api=Mock(side_effect=[response([offer()]),response([offer(),offer(priceMin=70)]),response([offer()])])
        service=Discovery(self.db,ENV,api,self.root)
        with patch("admin.discovery.reserve"):
            for stamp,(mode,total) in enumerate((("popular",1),("recommended",0),("item",1)), 1700000000):
                with patch("admin.discovery.time.time", return_value=stamp):
                    service.fetch(Search(mode=mode,term="42" if mode=="item" else ""))
                self.assertEqual(self.db.page("shopee")["total"],total)
        with self.db.db() as db:
            self.assertEqual([r[0] for r in db.execute("SELECT stamp FROM history ORDER BY stamp")],
                             [1700000000,1700000002])
        self.assertFalse(self.db.detail("shopee","42")["historico"])

    def test_conflicting_api_prices(self):
        service = Discovery(self.db,ENV,Mock(return_value=response([offer(),offer(priceMin=40)])),self.root)
        result = service.fetch(Search(mode="popular"))
        self.assertEqual(result["state"],"partial")
        self.assertEqual(result["done"],0)

    def test_discovery_cannot_bypass_revalidation(self):
        approved = dict(record()[1], decisao="elegiveis", publicavel=True,
                        imagem=offer()["imageUrl"], link=offer()["productLink"])
        with patch("admin.catalog.evaluate",return_value=approved):
            result = record()[1]
        self.assertEqual(result["decisao"],"revisao")
        self.assertFalse(result["publicavel"])
        self.assertIn("aguarda_revalidacao",result["motivos"])

    def test_hourly_limit_persists(self):
        reserve(self.db,"shopee",1)
        with self.assertRaises(lab.Stop):
            reserve(Catalog(self.root),"shopee",1)

    def test_disabled_invalid_and_rate_limit(self):
        with self.assertRaises(lab.Stop):
            Discovery(self.db).submit(Search(mode="recommended"))
        for args in (dict(mode="keyword",term='x"}'),dict(mode="category",term="999"),
                     dict(mode="popular",pages=4),dict(mode="local",url="x")):
            with self.assertRaises(ValidationError):
                Search(**args)
        service = Discovery(self.db,ENV,Mock(return_value=(429,{},None)),self.root)
        service.run(Search(mode="recommended"))
        self.assertEqual(service.status["reason"],"http_429")
        with self.assertRaisesRegex(lab.Stop,"limite_remoto"):
            reserve(self.db,"shopee",100)

    def test_mercado_livre_read_only(self):
        from collectors import MercadoLivreCollector
        product = MercadoLivreCollector(["mouse"]).parse(dict(
            id="MLB123",title="Mouse USB",permalink="https://mercadolivre.com.br/MLB123",
            price=90,currency_id="BRL",available_quantity=1))
        service = Discovery(self.db,{"ML_ACCESS_TOKEN":secrets.token_hex(10)})
        with patch("admin.discovery.MercadoLivreCollector") as collector:
            collector.return_value.collect.return_value=[product]
            collector.return_value.partial=False
            result=service.fetch(Search(market="mercadolivre",mode="keyword",term="mouse"))
        self.assertFalse(collector.call_args.kwargs["allow_refresh"])
        self.assertEqual(result["done"],1)
        self.assertEqual(self.db.detail("mercadolivre","MLB123")["decisao"],"revisao")

    def test_busy_worker_and_sanitized_failure(self):
        service=Discovery(self.db,ENV,Mock(side_effect=ValueError(ENV["SHOPEE_API_SECRET"])),self.root)
        spec=Search(mode="category",term="100578")
        with patch("admin.discovery.threading.Thread") as worker:
            service.submit(spec)
            worker.return_value.start.assert_called_once()
            with self.assertRaisesRegex(lab.Stop,"ocupado"):
                service.submit(spec)
        service.run(spec)
        self.assertEqual(service.status["state"],"error")
        self.assertNotIn(ENV["SHOPEE_API_SECRET"],json.dumps(service.info()))


class AccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_catalog_csrf_and_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            auth=Auth(root,lambda:1800000000)
            code=pyotp.TOTP(pyotp.random_base32())
            pwd=secrets.token_hex(12)
            auth.provision("kayan",pwd,code.secret,code.at(1800000000))
            auth.clock=lambda:1800000030
            service=Discovery(Catalog(root/"catalog"))
            with service.catalog.db() as db:
                service.catalog.save(db,record(),1)
            headers={"origin":ORIGIN,"x-kw-request":"admin"}
            app=create_app(auth,discovery=service)
            async with httpx.AsyncClient(base_url=ORIGIN,transport=httpx.ASGITransport(app=app)) as c:
                self.assertEqual((await c.get("/descoberta")).status_code,303)
                for path in ("/api/discovery?market=shopee","/api/discovery/status","/api/discovery/health",
                             "/api/discovery/shopee/42","/api/images/42"):
                    self.assertEqual((await c.get(path)).status_code,401)
                path="/api/discovery/search"
                spec={"mode":"recommended"}
                self.assertEqual((await c.post(path,headers=headers,json=spec)).status_code,401)
                await c.post("/api/login",headers=headers,json=dict(username="kayan",password=pwd,code=code.at(auth.clock())))
                self.assertEqual((await c.get("/api/discovery/health")).json()["size"],1)
                self.assertEqual((await c.post(path,json=spec)).status_code,403)
                self.assertEqual((await c.post(path,headers=headers,json=spec)).status_code,409)
                self.assertEqual((await c.get("/api/discovery?market=shopee&size=999")).status_code,422)
                res=await c.get("/api/discovery?market=shopee")
                self.assertEqual(res.json()["total"],1)
                self.assertNotIn("https://",res.text)
                with patch("admin.server.download",return_value=b"\xff\xd8\xff") as download:
                    for _ in range(2):
                        self.assertEqual((await c.get("/api/images/42")).headers["content-type"],"image/jpeg")
                    download.assert_called_once()
                auth.revoke("kayan")
                self.assertEqual((await c.get("/api/images/42")).status_code,401)
