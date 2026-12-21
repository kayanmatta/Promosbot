import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import pyotp
from fastapi import HTTPException
from pydantic import ValidationError

from .auth import Auth
from .catalog import Catalog
from .discovery import Discovery
from .radar import Archive, Draft, archive, inbox, save
from .server import ORIGIN, create_app
from .test_discovery import record

BASE = dict(market="shopee", nome="Panela inox")
FULL = dict(BASE, anuncio="42", vendedor="Teste", categoria="Panelas", preco="129,99",
            original="https://shopee.com.br/product/7/42", afiliado="https://s.shopee.com.br/test",
            observado="2025-01-01T10:00:00-03:00", vendas="0", nota="4.9", comprovante_loja="informada",
            fonte="campanha", referencia="200", variante="20cm", cupom="teste", condicoes="a verificar")
HEADERS = {"origin": ORIGIN, "x-kw-request": "admin"}


class RadarTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.catalog = Catalog(Path(tmp.name))

    def create(self, **fields):
        return save(self.catalog, Draft(**(BASE | fields)), "kayan")

    def test_incomplete_unknowns_and_permission(self):
        self.create()
        item = inbox(self.catalog, 1)["items"][0]
        self.assertEqual(item["etapa"], "complementar")
        self.assertIn("preço", item["faltam"])
        self.assertTrue(all(item[k] is None for k in ("preco", "vendas", "nota", "valor")))
        self.assertFalse(item["publicavel"])
        self.assertEqual(item["origem"], "manual")
        self.assertEqual(len(inbox(self.catalog, 1)["categories"]), 36)

    def test_complete_stays_in_review(self):
        self.create(**FULL)
        item = inbox(self.catalog, 1)["items"][0]
        self.assertEqual((item["etapa"], item["procedencia"], item["link_status"]),
                         ("validar", "insuficiente", "pendente"))
        self.assertEqual(item["vendas"], 0)
        self.assertFalse(item["qualificada"])
        self.assertEqual(item["origem"], "manual")
        self.assertEqual(item["entrada"]["fonte"], "campanha")
        self.assertEqual(item["preco"], 129.99)
        self.assertEqual(self.catalog.page("shopee")["total"], 0)

    def test_archive_preserves_history_and_other_entries(self):
        first = self.create()
        other = self.create(nome="Outra oferta")
        request = Archive(market="shopee", **{k:first[k] for k in ("key", "revision")})
        archive(self.catalog, request, "kayan")
        self.assertEqual([r["id"] for r in inbox(self.catalog, 1)["items"]], [other["key"]])
        with self.catalog.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM history WHERE id=?", (first["key"],)).fetchone()[0], 2)
        with self.assertRaises(HTTPException):
            archive(self.catalog, request, "kayan")
        with self.assertRaises(HTTPException):
            self.create(key=first["key"], revision=first["revision"])

    def test_validation(self):
        for fields in ({"nome":" "}, {"market":"invalido"}, {"preco":"0"}, {"preco":"-1"},
                       {"preco":"NaN"}, {"preco":"1.001"}, {"preco":True}, {"nota":"5.1"},
                       {"unidades":"0"}, {"observado":"2199-01-01T10:00:00Z"}, {"publicavel":True},
                       {"categoria":"inventada"}, {"decisao":"aprovada"}, {"anuncio":"MLB42"}):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.create(**fields)
        for data in ({}, {"market":"amazon"}, {"nome":"Teste"}):
            with self.assertRaises(ValidationError):
                Draft(**data)

    def test_untrusted_inputs(self):
        for fields in ({"nome":"<script>test</script>"}, {"notas":"token=private"},
                       {"original":"https://shopee.com.br.evil.invalid/x"},
                       {"original":"http://shopee.com.br/test"},
                       {"afiliado":"https://example@shopee.com.br/x"},
                       {"afiliado":"https://amzn.to/test"}, {"afiliado":"javascript:alert(1)"},
                       {"imagem":"https://127.0.0.1/x", "autorizada":True},
                       {"imagem":"https://cf.shopee.com.br/file/test"},
                       {"original":"https://shopee.com.br/x?url=https%3A%2F%2F127.0.0.1"}):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.create(**fields)

    def test_markets_and_no_network(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError), patch("socket.create_connection", side_effect=AssertionError):
            for market, url in (("shopee","s.shopee.com.br"), ("mercadolivre","meli.la"),
                                ("amazon","amzn.to"), ("kabum","www.awin1.com")):
                self.create(market=market, afiliado="https://"+url+"/test")
                self.assertEqual(self.catalog.page(market)["total"],0)
            self.create(imagem="https://cf.shopee.com.br/file/test", autorizada=True)
        with self.catalog.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM offers WHERE photo<>''").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM requests").fetchone()[0],0)

    def test_revision_and_conflicts(self):
        first = self.create(**FULL)
        edit = dict(FULL, key=first["key"], revision=first["revision"], preco="95")
        save(self.catalog, Draft(**edit), "wallace")
        for changes in (edit, {"anuncio":"42"}, {"original":FULL["original"]+"?tag=2"}, {"afiliado":FULL["afiliado"]}):
            with self.assertRaises(HTTPException) as e:
                self.create(**changes)
            self.assertEqual(e.exception.status_code,409)
        item = inbox(self.catalog, 1)["items"][0]
        self.assertEqual([item["criado_por"],item["editado_por"]],["kayan","wallace"])
        with self.catalog.db() as db:
            rows=db.execute("SELECT listing,data FROM history ORDER BY rowid").fetchall()
            self.assertEqual([json.loads(r["data"])["preco"] for r in rows],[129.99,95])
            self.assertTrue(all(r["listing"] is None for r in rows))
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],4)

    def test_awin_and_local_references(self):
        base = "https://www.awin1.com/cread.php?ued=https%3A%2F%2F"
        self.create(market="kabum", afiliado=base+"www.kabum.com.br%2Fproduto%2F22")
        for host in ("other.invalid", "localhost", "www.awin1.com"):
            with self.assertRaises(ValidationError):
                self.create(market="kabum", afiliado=base+host+"%2Ftest")
        self.create(market="mercadolivre", anuncio="123")
        with self.assertRaises(HTTPException):
            self.create(market="mercadolivre", anuncio="MLB-123")
        self.assertTrue(self.create(market="mercadolivre", anuncio="MLB124")["similar"])

    def test_api_overlap(self):
        self.create(**FULL)
        with self.catalog.db() as db:
            for key in (42,43):
                self.catalog.save(db,record(key),1800000000)
        self.assertTrue(inbox(self.catalog,1)["items"][0]["linked"])
        self.assertEqual(self.catalog.page("shopee")["total"],2)
        with self.assertRaises(HTTPException):
            self.create(anuncio="43")

    def test_pagination(self):
        for n in range(13):
            self.create(anuncio=str(100+n))
        self.assertEqual(len(inbox(self.catalog,1)["items"]),12)
        self.assertEqual(len(inbox(self.catalog,2)["items"]),1)


class PrivateRadar(unittest.IsolatedAsyncioTestCase):
    async def test_guards_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = 1800000000
            auth = Auth(Path(tmp), lambda: now)
            otp = pyotp.TOTP(pyotp.random_base32())
            auth.provision("kayan", "synthetic-password", otp.secret, otp.at(now))
            now += 30
            discovery = Discovery(Catalog(Path(tmp)/"catalog"))
            app = create_app(auth, discovery=discovery)
            async with httpx.AsyncClient(base_url=ORIGIN, transport=httpx.ASGITransport(app=app)) as c:
                self.assertEqual((await c.get("/radar")).status_code,303)
                self.assertEqual((await c.get("/api/radar")).status_code,401)
                pilot = dict(action="approve", destino="simulado", market="shopee", key="manual-"+"a"*32, revision="a"*64)
                self.assertEqual((await c.post("/api/radar/pilot",json=pilot,headers=HEADERS)).status_code,401)
                self.assertEqual((await c.post("/api/radar",json=BASE,headers=HEADERS)).status_code,401)
                self.assertEqual((await c.post("/api/radar/interpret",json={"text":"Produto"},headers=HEADERS)).status_code,401)
                self.assertEqual((await c.post("/api/radar/batch",json={"text":"Produto"},headers=HEADERS)).status_code,401)
                self.assertEqual((await c.post("/api/radar/archive",json={"market":"shopee","key":"manual-"+"a"*32,"revision":"b"*64},headers=HEADERS)).status_code,401)
                await c.post("/api/login",headers=HEADERS,json=dict(username="kayan",password="synthetic-password",code=otp.at(now)))
                self.assertEqual((await c.post("/api/radar",json=BASE)).status_code,403)
                self.assertEqual((await c.post("/api/radar/pilot",json=pilot)).status_code,403)
                self.assertEqual((await c.post("/api/radar/pilot",json=pilot,headers=HEADERS)).status_code,409)
                self.assertEqual((await c.post("/api/radar/interpret",json={"text":"Produto"})).status_code,403)
                self.assertEqual((await c.post("/api/radar/batch",json={"text":"Produto"})).status_code,403)
                batch = await c.post("/api/radar/batch",json={"text":"Produto\nhttps://meli.la/a"},headers=HEADERS)
                self.assertEqual(batch.status_code,200)
                self.assertTrue(batch.json()["items"][0]["importavel"])
                self.assertEqual((await c.get("/api/radar")).json()["total"],0)
                parsed = await c.post("/api/radar/interpret",json={"text":"Produto\nPor R$ 50,00\nhttps://meli.la/exemplo"},headers=HEADERS)
                self.assertEqual(parsed.status_code,200)
                self.assertFalse(parsed.json()["publicavel"])
                self.assertEqual(parsed.json()["campos"]["preco"],"50.00")
                self.assertNotIn("afiliado",parsed.json()["campos"])
                self.assertEqual((await c.get("/api/radar")).json()["total"],0)
                self.assertEqual((await c.post("/api/radar/interpret",json={"text":"token=private"},headers=HEADERS)).status_code,422)
                bad = await c.post("/api/radar",json=dict(BASE,notas="token=private"),headers=HEADERS)
                self.assertEqual(bad.status_code,422)
                self.assertNotIn("private",bad.text)
                self.assertEqual((await c.post("/api/radar",json=FULL,headers=HEADERS)).status_code,200)
                entry=(await c.get("/api/radar")).json()["items"][0]
                saved=await c.post("/api/radar",headers=HEADERS,json=dict(FULL,key=entry["id"],
                    revision=entry["revision"],condicao="novo",natureza="real",disponibilidade="disponivel",
                    prova_comercial="Documento de oportunidade conferido",prova_afiliado="Emissão oficial conferida",
                    cupom="",condicoes="",pix="119.90"))
                self.assertEqual(saved.status_code,200)
                op=dict(market="shopee",key=entry["id"],revision=saved.json()["revision"],destino="simulado",
                        confirmado=True,disponivel=True,preco="129.99",variante="20cm",evidencia="Conferido no vendedor")
                for action,state in (("preview","preview"),("approve","approved"),("reserve","PROCESSING"),
                                     ("copy","PROCESSING"),("copied","PROCESSING"),("unknown","UNKNOWN")):
                    result=await c.post("/api/radar/pilot",headers=HEADERS,json=dict(op,action=action))
                    self.assertEqual(result.status_code,200)
                    self.assertEqual(result.json()["state"],state)
                    if action=="preview":
                        self.assertIn("119,90",result.json()["message"])
                self.assertEqual((await c.get("/api/radar")).json()["total"],1)
                self.assertEqual((await c.get("/api/ml/status")).json()["discovery"],"disabled")
                self.assertIsNone(discovery.scheduler)
                with auth.connection() as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM audit WHERE action='radar_create' AND outcome='authorized'").fetchone()[0],1)
