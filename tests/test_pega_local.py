import json
import time
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from config import Settings
from kw_pega_local import PATH, MAX_BYTES, fetch, parse, probe, source_id
from kw_v23 import Builder, collect_signals, config_errors, source_ids
from kw_radar_intake import RadarIntake
from main import run_cycle
from storage import SeenStore
from tests.test_v23 import LISTING, SOCIAL, AMAZON, Channel
from tests.test_ml_v231 import row as evidence_row
from kw_ml_v231 import provider_product

NOW = datetime.now(timezone.utc)
TOKEN = "po_live_" + "a"*48
FAMILY = "https://www.mercadolivre.com.br/fone/p/MLB987654321"
DIRECT = LISTING+"?matt_word=third&matt_tool=999&ref=untrusted"
SHOPEE = "https://shopee.com.br/product/123456/987654321"


def offer(id="ofr_1", url=DIRECT, **kwargs):
    return {"id": id, "exemplo": 0, "status": "nova", "criado_em": NOW.isoformat(),
            "url_original": url, "url_afiliado": SOCIAL, "preco": 1,
            "titulo": "Untrusted title", "texto_original": "private source text",
            "imagem_url": "https://example.org/image.jpg", **kwargs}


def payload(*offers):
    return json.dumps({"ofertas": list(offers)}).encode()


class PegaLocalTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Settings(v23_enabled=True, admission_mode="active", require_affiliate=True,
                            v23_pega_token=TOKEN, send_interval_seconds=0, promo_admission="0,0,0,0")
        self.store = SeenStore(":memory:")
        self.addCleanup(self.store.close)

    def test_exact_known_api_contract_and_rejected_rows(self):
        rows = [offer(), offer("demo", exemplo=1), offer("rejected", status="descartada"),
                offer("old", criado_em=(NOW-timedelta(hours=1)).isoformat()),
                offer("missing-tz", criado_em="2026-12-18T21:30:00"),
                offer("future", criado_em=(NOW+timedelta(minutes=1)).isoformat()),
                offer("unknown", url="https://example.org/p", url_afiliado="https://example.org"),
                offer("aggregator", url="https://example.org/p", url_afiliado=AMAZON),
                offer("family", FAMILY),
                offer("sent", SHOPEE, status="enviada")]
        posts, counts = parse(payload(*rows), NOW)
        self.assertEqual(counts["pega_received"], 10)
        self.assertEqual(counts["pega_outside_window"], 2)
        self.assertEqual(counts["pega_invalid_date"], 1)
        self.assertEqual(counts["pega_ignored"], 2)
        self.assertEqual(counts["pega_no_market_url"], 1)
        self.assertEqual(counts["pega_fallback_hints"], 1)
        self.assertEqual(len(posts), 4)
        self.assertNotIn("private source text", repr(posts))
        self.assertNotIn("ofr_1", repr(posts))

    def test_uses_only_fixed_loopback_get_even_when_redirected(self):
        conn = Mock()
        response = Mock(status=302)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        conn.getresponse.return_value = response
        with patch("kw_pega_local.http.client.HTTPConnection", return_value=conn) as make:
            status, raw = fetch(3000,TOKEN,time.monotonic()+5)
        self.assertEqual((status,raw),(302,b""))
        self.assertEqual(make.call_args.args,("127.0.0.1",3000))
        self.assertEqual(conn.request.call_args.args,("GET",PATH))
        self.assertEqual(conn.request.call_args.kwargs["headers"]["Authorization"],"Bearer "+TOKEN)
        self.assertEqual(conn.request.call_count,1)
        response.read.assert_not_called()
        conn.close.assert_called_once()

    def test_disabled_bad_token_or_port_no_requests(self):
        for cfg in (replace(self.cfg,v23_enabled=False), replace(self.cfg,v23_pega_token=""),
                    replace(self.cfg,v23_pega_port=0), replace(self.cfg,v23_pega_token="wrong")):
            transport=Mock()
            result=probe(cfg,transport=transport)
            self.assertEqual(result["state"],"not_configured")
            transport.assert_not_called()
        self.assertTrue(config_errors(replace(self.cfg,v23_pega_port=0)))
        self.assertFalse(config_errors(self.cfg))
        self.assertIn(TOKEN,self.cfg.secrets())

    def test_probe_only_aggregate_no_external_lookup_or_db(self):
        transport=Mock(return_value=(200,payload(offer(),offer("family",FAMILY),offer("other",AMAZON))))
        result=probe(self.cfg,transport=transport,now=NOW)
        self.assertEqual(result["direct_mercadolivre"],1)
        self.assertEqual(result["ml_catalog_family"],1)
        self.assertEqual(result["direct_amazon"],1)
        self.assertFalse(result["publication"])
        self.assertNotIn(TOKEN,json.dumps(result))
        self.assertNotIn(DIRECT,json.dumps(result))

    def test_automatic_collection_dedup_and_no_price_claim_without_authorized_source(self):
        network=Mock(side_effect=AssertionError("No external lookup for direct URLs"))
        transport=Mock(return_value=(200,payload(offer(),offer("family",FAMILY))))
        products,counts=collect_signals(self.store,self.cfg,None,now=NOW,request=network,
                                       pega_transport=transport)
        self.assertEqual(products,[])
        self.assertEqual(counts["new_signals"],2)
        self.assertEqual(counts["pega_catalog_only"],1)
        self.assertEqual(counts["resolved_mercadolivre"],1)
        candidates,_=RadarIntake(self.store,source_ids(self.cfg)).page()
        self.assertEqual({c["received_url"] for c in candidates},{LISTING,FAMILY})
        self.assertNotIn("third",json.dumps(candidates))
        self.assertNotIn("private source text",json.dumps(candidates))
        _,again=collect_signals(self.store,self.cfg,None,now=NOW,request=network,
                                pega_transport=transport)
        self.assertEqual(again.get("new_signals",0),0)
        self.assertEqual(RadarIntake(self.store,set()).page(),([],None))

    def test_family_never_looked_up_as_listing(self):
        lookup=Mock()
        # Explicit test injection: no network on catalog even with auth supplied.
        products,counts=collect_signals(self.store,self.cfg,object(),now=NOW,lookup=lookup,
                pega_transport=lambda *_:(200,payload(offer("family",FAMILY))))
        self.assertEqual(products,[])
        self.assertEqual(counts["pega_catalog_only"],1)
        lookup.assert_not_called()

    def test_prefer_exact_listing_over_catalog_family(self):
        posts, counts = parse(payload(offer(url=FAMILY,url_afiliado=DIRECT)), NOW)
        self.assertEqual(posts[0].urls,(DIRECT,))
        self.assertEqual(counts["pega_fallback_hints"],1)

    def test_full_authorized_pipeline_simulated(self):
        # Pega's R$ 1.00 is not used; independent provider supplies all facts.
        p=provider_product(evidence_row(),NOW)
        auth=object()
        lookup=Mock(return_value=p)
        products,counts=collect_signals(self.store,self.cfg,auth,now=NOW,lookup=lookup,
                pega_transport=lambda *_:(200,payload(offer())))
        self.assertEqual(products,[p])
        self.assertEqual(p.price,50)
        self.assertEqual(counts["verified"],1)
        cfg=replace(self.cfg,v23_ml_converter_url="https://converter.example.org/v1",
                    v23_ml_converter_token="fixture",ml_matt_word="kw",ml_matt_tool="12345")
        self.store.record_prices(replace(p,price=100,fetched_at=NOW-timedelta(days=d)) for d in range(1,11))
        send=Mock(return_value={"external_id":p.external_id,"affiliate_url":SOCIAL})
        builder=Builder(cfg,self.store,current_products=products,ml_auth=auth,lookup=lookup,send=send,
                        resolver=lambda _:("mercadolivre",p.external_id,LISTING))
        channel=Channel()
        report,_=run_cycle(cfg,[channel],builder,self.store,products,[],now=NOW,sleep=lambda _:None)
        self.assertEqual(report.confirmed_publications,1)
        self.assertIn("50,00",channel.sent[0])
        self.assertNotIn("R$ 1,00",channel.sent[0])
        self.assertIn(SOCIAL,channel.sent[0])

    def test_reject_invalid_response_size_shape_and_http_errors(self):
        for bad in (b'{}',b'{"ofertas":{}}',b"x"*(MAX_BYTES+1),payload(*[offer(str(i)) for i in range(51)])):
            self.assertEqual(probe(self.cfg,transport=lambda *_:(200,bad),now=NOW)["state"],"error")
        for code in (302,401,429,500):
            result=probe(self.cfg,transport=lambda *_:(code,b"private"),now=NOW)
            self.assertEqual(result["state"],"error")
            self.assertEqual(result["pega_http_status"],code)
            self.assertNotIn("private",json.dumps(result))

    def test_conflicting_events_and_source_revocation(self):
        posts,counts=parse(payload(offer(),offer(url=AMAZON)),NOW)
        self.assertEqual(posts,[])
        self.assertEqual(counts["pega_conflicts"],1)
        self.assertEqual(source_ids(self.cfg),{source_id(self.cfg)})
        self.assertEqual(source_ids(replace(self.cfg,v23_pega_token="")),set())

if __name__=="__main__":
    unittest.main()
