import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from . import adaptive
from .catalog import Catalog
from .discovery import Discovery, Search, keyword_search, lab, next_search, reserve
from .test_discovery import ENV, offer, response


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name)
        self.catalog = Catalog(self.path)
        self.transport = Mock(return_value=response([offer()]))
        self.service = Discovery(self.catalog,ENV,self.transport,self.path)

    def test_config_and_lab_isolation(self):
        self.assertEqual((self.service.interval,self.service.budget),(30,300))
        self.assertEqual(lab.Client(ENV,1000).limit,100)
        env = dict(ENV,SHOPEE_API_HOURLY_BUDGET="512",SHOPEE_API_RATE_LIMIT="401",
                   SHOPEE_API_DISCOVERY_SECONDS="42")
        health = Discovery(self.catalog,env).health()
        self.assertEqual((health["interval"],health["limit"],health["strategy"]),(42,401,"adaptive"))
        for value in ("0","-1","nan"):
            with self.assertRaises(ValueError):
                Discovery(self.catalog,dict(ENV,SHOPEE_API_DISCOVERY_SECONDS=value))

    def test_single_worker_across_instances(self):
        with adaptive.exclusive(self.catalog):
            with self.assertRaisesRegex(lab.Stop,"ocupado"):
                self.service.fetch(Search(mode="recommended"))
        self.transport.assert_not_called()
        self.service.fetch(Search(mode="recommended"))
        self.transport.assert_called_once()

    def test_retries_pages_and_manual_share_hourly_limit(self):
        env = dict(ENV,SHOPEE_API_HOURLY_BUDGET="3",SHOPEE_API_MAX_RETRIES="1")
        self.transport.side_effect=[(503,{},None),response([offer()],True),response([offer(45)])]
        service = Discovery(self.catalog,env,self.transport,self.path)
        with patch("time.sleep"),patch("time.time",side_effect=iter(range(1800000000,1800000300))):
            result=service.fetch(Search(mode="popular",pages=3),automatic=True)
            self.assertEqual(result["done"],2)
            with self.assertRaisesRegex(lab.Stop,"orcamento"):
                service.fetch(Search(mode="item",term="42"))
            self.assertEqual(service.health()["used"],3)
            with self.assertRaisesRegex(lab.Stop,"orcamento"):
                service.plan()
        self.assertEqual(self.transport.call_count,3)

    def test_old_manual_job_cap_does_not_block_auto(self):
        for _ in range(30):
            reserve(self.catalog,"jobs",30)
        with patch("admin.discovery.threading.Thread"):
            with self.assertRaisesRegex(lab.Stop,"orcamento"):
                self.service.submit(Search(mode="recommended"))
            self.service.submit(Search(mode="popular"),automatic=True)

    def test_rotates_healthy_and_recovers(self):
        now=datetime.now(timezone.utc)
        with self.catalog.db() as db:
            db.execute("INSERT INTO api_health(mode,pause,failures) VALUES('popular',?,2)",(time.time()+90,))
        self.assertEqual(next_search(self.catalog,{},now).mode,"keyword")
        with self.catalog.db() as db:
            db.execute("UPDATE api_health SET pause=1")
            db.execute("UPDATE rotation SET step=0 WHERE name='shopee'")
        self.assertEqual(next_search(self.catalog,{},now).mode,"popular")
        self.service.run(Search(mode="popular"),True)
        self.assertFalse(self.service.health()["degraded"])

    def test_global_pause(self):
        reserve(self.catalog,"shopee_pause",1)
        with self.assertRaisesRegex(lab.Stop,"limite_remoto"):
            self.service.plan()
        self.transport.assert_not_called()

    def test_all_terms_reachable_with_healthy_modalities(self):
        now=datetime.now(timezone.utc)
        routes=[next_search(self.catalog,{},now) for _ in range(162)]
        self.assertEqual(len({s.term for s in routes if s.mode=="keyword"}),108)

    def test_repeated_set_in_different_order_slows_query(self):
        spec=Search(mode="popular",pages=3)
        self.transport.side_effect=[response([offer(),offer(44)]),response([offer(44),offer()]),
                                    response([offer(45)])]
        now=int(time.time())
        for advance,expected in [(0,0),(901,1),(2702,0)]:
            with patch("time.time",return_value=now+advance):
                data=self.service.fetch(spec,automatic=True)
                self.assertEqual(data["streak"],expected)
                self.assertEqual(data["resume"]-now-advance,900*2**expected)
                if expected:
                    later=datetime.fromtimestamp(now+advance+902,timezone.utc)
                    self.assertNotEqual(next_search(self.catalog,{},later).mode,"popular")

    def test_continue_after_third_page_and_stop_on_repeat(self):
        self.transport.side_effect=[response([offer(i)],True) for i in [41,42,43,44,44]]
        with patch("admin.discovery.reserve"),patch("time.sleep"):
            result=self.service.fetch(self.service.plan(),automatic=True)
            self.assertEqual(result["following"],4)
            with self.catalog.db() as db:
                db.execute("UPDATE rotation SET step=0 WHERE name='shopee'")
            result=self.service.fetch(self.service.plan(),automatic=True)
        self.assertEqual((result["first"],result["last"],result["following"]),(4,5,1))
        self.assertIn(b"page:4",self.transport.call_args_list[3].args[0])
        self.assertEqual(self.catalog.page("shopee")["total"],4)

    def test_nonconsecutive_repetition_stops_at_first_known_page(self):
        self.transport.side_effect=[response([offer(i)],True) for i in [41,42,43,44,41]]
        with patch("admin.discovery.reserve"),patch("time.sleep"):
            for page in (1,3,5):
                spec=Search(mode="recommended",pages=2)
                spec._first=page
                result=self.service.fetch(spec,automatic=True)
        self.assertEqual(result["reason"],"pagina_repetida")
        self.assertEqual((result["following"],result["streak"]),(1,1))
        self.assertEqual(self.transport.call_count,5)
        self.assertEqual(self.catalog.page("shopee")["total"],4)

    def test_validation_cap_before_network(self):
        self.service.validation=True
        self.service.attempts=60
        with self.assertRaisesRegex(lab.Stop,"orcamento"):
            self.service.fetch(keyword_search(0))
        self.transport.assert_not_called()
