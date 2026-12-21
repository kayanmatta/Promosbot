import json
import threading
import time
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from . import api_health
from .catalog import Catalog
from .discovery import keyword_search, Discovery, Search, next_search, item_lookup, operation
from .test_discovery import ENV, offer, response, record


class ResilienceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.catalog = Catalog(self.root)
        self.api = Mock()
        self.service = Discovery(self.catalog,ENV,self.api,self.root)
        self.error = (200,{"errors":[{"message":"PRIVATE","extensions":{"code":10000,
                     "requestId":"0123456789abcdef"}}]},None)
        self.spec = Search(mode="keyword",term="fone")
        for target in ("admin.discovery.reserve","time.sleep"):
            mock = patch(target)
            mock.start()
            self.addCleanup(mock.stop)

    def test_default_and_cursor_after_restart(self):
        self.assertIn("sortType:2",operation(self.spec)[2])
        now = datetime.now(timezone.utc)
        self.assertEqual(next_search(self.catalog,{},now).mode,"popular")
        self.assertEqual(next_search(Catalog(self.root),{},now).mode,"keyword")
        self.assertEqual(operation(item_lookup("42"))[2],"itemId:42")

    def test_recommendations_visible_by_sales_until_expiry(self):
        self.api.return_value=response([offer(sales=33214)])
        self.service.fetch(Search(mode="recommended"))
        self.assertEqual(self.catalog.page("shopee",view="popular")["itens"][0]["vendas"],33214)
        with patch("time.time",return_value=time.time()+86401):
            self.assertEqual(self.catalog.page("shopee",view="popular")["total"],0)
            self.assertEqual(self.catalog.page("shopee")["total"],1)

    def test_automatic_loop_without_browser(self):
        from .auth import Auth
        self.api.return_value=response([offer()])
        finished=threading.Event()
        run=self.service.run
        def signal(*args):
            run(*args)
            finished.set()
        self.service.run=signal
        self.assertFalse(self.service.health()["automatic"])
        try:
            auth=Auth(self.root/"auth")
            self.service.automate(auth)
            self.service.automate(auth)
            self.assertTrue(finished.wait(5))
            data=self.service.health()
            self.assertTrue(data["automatic"])
            self.assertGreater(data["next_at"],time.time()+25)
            self.assertTrue(data["logs"][0]["automatic"])
            self.assertEqual(data["size"],1)
            self.assertEqual(data["completed"],0)
            self.api.assert_called_once()
        finally:
            self.service.stop.set()
            self.service.scheduler.join(2)

    def test_real_rotation_and_local_only_health(self):
        self.api.side_effect=[response([offer(),offer()]),response([]),self.error]
        self.service.run(keyword_search(0),True)
        self.service.run(keyword_search(0),True)
        self.service.run(keyword_search(36),True)
        self.service.env=dict(ENV,SHOPEE_API_MAX_RETRIES="0")
        self.service.run(keyword_search(1),True)
        with self.catalog.db() as db:
            db.execute("INSERT INTO requests VALUES(?,?)",(time.time(),"shopee"))
        data=Discovery(Catalog(self.root),ENV,self.api,self.root).health()
        self.assertEqual(data["completed"],2)
        self.assertEqual(data["categories"][0]["count"],2)
        self.assertEqual(data["categories"][1]["count"],0)
        self.assertEqual(data["used"],1)
        self.assertEqual(data["counts"]["created"],1)
        self.assertEqual(data["counts"]["duplicates"],1)
        self.assertEqual([x["size"] for x in data["trend"]],[1,1])
        self.assertEqual(data["modes"][0]["ok"],2)
        self.assertEqual(data["modes"][0]["attempts"],3)
        self.assertEqual([l["state"] for l in data["logs"]],["error","empty","cached","done"])
        self.assertTrue(data["last_failure"])
        self.assertEqual(self.api.call_count,3)

    def test_safe_manual_search(self):
        private="livre privado"
        self.api.return_value=response([])
        self.service.run(Search(mode="keyword",term=private))
        data=json.dumps(self.service.health())
        self.assertNotIn(private,data)
        self.assertNotIn(ENV["SHOPEE_API_SECRET"],data)

    def test_open_isolated_and_probe(self):
        self.api.side_effect = [self.error,self.error,response([offer()]),response([])]
        for _ in range(3):
            self.service.run(self.spec)
        self.assertEqual(self.service.status["reason"],"pausa_modalidade")
        self.assertEqual(self.api.call_count,2)
        self.service.run(Search(mode="popular"))
        self.assertEqual(self.service.status["state"],"done")
        with self.catalog.db() as db:
            db.execute("UPDATE api_health SET pause=1 WHERE mode='keyword_sales'")
            events = [tuple(r) for r in db.execute("SELECT * FROM api_attempts")]
        self.assertIn("0123456789abcdef",str(events))
        for value in ("PRIVATE","fone",ENV["SHOPEE_API_SECRET"]):
            self.assertNotIn(value,str(events))
        with self.catalog.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM api_attempts WHERE code='10000'").fetchone()[0],2)
        self.service.run(self.spec)
        self.assertEqual(self.service.status["state"],"empty")
        self.assertFalse(self.service.info()["health"]["degraded"])

    def test_bounded_backoff_and_clean_id(self):
        self.assertEqual(api_health.request_id({"errors":[{"message":"System Error. Request ID: ffffffffffff"}]},None),"ffffffffffff")
        self.assertIsNone(api_health.request_id({"extensions":{"requestId":"secret=INVALID"}},"https://private"))
        self.service.env=dict(ENV,SHOPEE_API_MAX_RETRIES="2")
        self.api.side_effect=[(503,{},None)]*3
        with patch("admin.api_health.random.uniform",return_value=.2), patch("time.sleep") as sleep:
            self.service.run(self.spec)
        self.assertEqual(self.api.call_count,2)
        sleep.assert_any_call(1.2)
        self.assertEqual(self.service.status["reason"],"http_503")
        self.assertIn("keyword_sales",self.service.info()["health"]["paused"])

    def test_repeat_and_no_cache_observation(self):
        self.api.return_value=response([offer(),offer(43)],True)
        spec=Search(mode="popular",pages=3)
        result=self.service.fetch(spec)
        self.assertEqual((result["duplicates"],result["created"],result["reason"]),(2,2,"sem_novos_ids"))
        self.assertEqual(self.service.fetch(spec)["state"],"cached")
        self.assertEqual(self.api.call_count,2)
        last=Discovery(Catalog(self.root),ENV,self.api,self.root).info()
        self.assertEqual((last["state"],last["created"]),("previous",2))
        self.assertEqual(len(self.catalog.detail("shopee","42")["observacoes"]),1)

    def test_range_is_not_a_linked_price(self):
        self.api.return_value=response([offer(priceMax=200)])
        self.service.fetch(item_lookup("42"))
        detail=self.catalog.detail("shopee","42")
        self.assertFalse(detail["historico"])
        sample=detail["observacoes"][0]
        self.assertEqual((sample["preco"],sample["maximo"],sample["vinculado"]),(100,200,0))

    def test_same_price_new_observation_only_on_direct_read(self):
        with self.catalog.db() as db:
            r=record()
            self.catalog.save(db,r,1)
            self.catalog.save(db,r,2,observation=True)
            self.catalog.save(db,r,2,observation=True)
        self.assertEqual(len(self.catalog.detail("shopee","42")["observacoes"]),2)

    def test_audit_off_main_list(self):
        with self.catalog.db() as db:
            self.catalog.save(db,record(productName="Console Playstation 4"),1)
        self.assertEqual(self.catalog.page("shopee",view="audit")["total"],1)
        self.assertEqual(self.catalog.page("shopee")["total"],0)

    def test_accessory_does_not_inherit_brand(self):
        from tools.global_catalog import classify, OUT
        for title in ("Estojo para fone JBL", "Bateria compatível com notebook", "Capa de silicone para controle PS5"):
            self.assertEqual(classify({"title":title},"unknown")[0],OUT)
        self.assertEqual(classify({"title":"Fone bluetooth com cabo USB para academia"},"main")[0],"Fones sem fio")

    def test_migration_rolls_back(self):
        with self.catalog.db() as db:
            db.execute("PRAGMA user_version=3")
            db.execute("DROP TABLE rotation")
        with patch("admin.api_health.schema",side_effect=ValueError),self.assertRaises(ValueError):
            Catalog(self.root)
        with self.catalog.db() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],3)
        Catalog(self.root)
        with self.catalog.db() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],4)
