import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from collection_budget import Policy
from config import Settings
from kw_ml_v231 import VerifiedCatalog, merge_verified, provider_product, status, verify_search
from kw_v23 import Builder, config_errors, ml_item
from main import build_collectors, run_cycle
from storage import SeenStore
from tests.test_v23 import Channel, LISTING, SOCIAL, TITLE, item, product
from utils import HttpError

NOW = datetime.now(timezone.utc)
ID = "MLB123456789"
URL = "https://catalog.example.org/offers"


def row():
    return {"id": ID, "url": LISTING, "title": TITLE, "price": 50, "original_price": 100,
            "currency_id": "BRL", "condition": "new", "status": "active", "variations": [],
            "seller": "1", "identity": {"brand": "Sony", "model": "WH-1000XM5", "interface": "Bluetooth"},
            "observed_at": NOW.isoformat(),
            "availability": {"state": "available", "origin": "authorized", "confidence": "verified",
                             "checked_at": NOW.isoformat()}, "rating": 4.9, "rating_count": 100,
            "affiliate_url": "https://www.mercadolivre.com.br/social/third"}


class ML231Tests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")
        self.addCleanup(self.store.close)
        self.cfg = Settings(v23_enabled=True, require_affiliate=True, admission_mode="active",
                            promo_admission="0,0,0,0", send_interval_seconds=0,
                            collection=Policy(requests=2, interval=0),
                            ml_matt_word="kw", ml_matt_tool="12345",
                            v23_ml_verified_url=URL, v23_ml_verified_token="catalog-secret",
                            v23_ml_converter_url="https://converter.example.org/links",
                            v23_ml_converter_token="converter-secret")

    def test_provider_requires_authenticated_evidence_and_exact_listing(self):
        self.assertFalse(config_errors(self.cfg))
        self.assertTrue(config_errors(replace(self.cfg, v23_ml_verified_token="")))
        self.assertTrue(config_errors(replace(self.cfg, v23_ml_verified_url=URL+"?id=1")))
        self.assertIn("catalog-secret", self.cfg.secrets())
        p = provider_product(row(), NOW)
        self.assertEqual(p.external_id, ID)
        self.assertIsNone(p.affiliate_url)
        self.assertEqual(p.seller, "1")
        for override in (
            {"variations": [{}]}, {"variations": None}, {"condition": "used"},
            {"currency_id": "USD"}, {"seller": ""}, {"id": "MLB10"}, {"url": LISTING+"?variation=1"},
            {"status": "paused"}, {"availability": None},
            {"observed_at": (NOW-timedelta(hours=1)).isoformat()},
            {"availability": row()["availability"] | {"confidence":"reported"}},
            {"availability": row()["availability"] | {"variant":"red"}},
        ):
            with self.subTest(override=override):
                self.assertIsNone(provider_product(row() | override, NOW))
        for key in ("variations", "condition", "seller", "observed_at"):
            bad = row()
            del bad[key]
            self.assertIsNone(provider_product(bad, NOW))

    def test_independent_provider_collect_and_publish_without_ml_oauth(self):
        fetch = Mock(side_effect=[[row()], row()])
        provider = VerifiedCatalog(URL, "catalog-secret", fetch=fetch, now=lambda: NOW)
        collected = provider.collect()
        p, = collected
        self.assertEqual(p.price, 50)
        self.assertEqual(fetch.call_args.args, (URL, {"Authorization":"Bearer catalog-secret"}))
        self.assertFalse(self.cfg.ml_api_enabled)
        collector, = build_collectors(self.cfg)
        self.assertIsInstance(collector, VerifiedCatalog)
        self.store.record_prices(replace(p, price=100, fetched_at=NOW-timedelta(days=d)) for d in range(1,11))
        convert = Mock(return_value={"external_id":ID,"affiliate_url":SOCIAL})
        builder = Builder(self.cfg, self.store, ml_auth=provider, lookup=provider.lookup,
                          send=convert, resolver=lambda _:("mercadolivre",ID,LISTING),
                          current_products=collected)
        channel = Channel()
        report, _ = run_cycle(self.cfg, [channel], builder, self.store, collected, [], now=NOW,
                              sleep=lambda _:None)
        self.assertEqual(report.confirmed_publications, 1)
        self.assertIn(SOCIAL, channel.sent[0])
        self.assertEqual(fetch.call_args.args, (URL+"?external_id="+ID, {"Authorization":"Bearer catalog-secret"}))
        self.assertEqual(convert.call_count, 1)

    def test_provider_revalidation_rejects_changed_price_seller_or_identity(self):
        p = provider_product(row(), NOW)
        for change in ({"price": 60}, {"seller":"2"}, {"identity":{"brand":"Another"}}):
            provider = VerifiedCatalog(URL, "secret", fetch=lambda *_:row()|change, now=lambda:NOW)
            converter = Mock()
            b = Builder(self.cfg, self.store, ml_auth=provider, lookup=provider.lookup, send=converter)
            self.assertFalse(b.build(p).tracked)
            converter.assert_not_called()

    def test_search_results_never_feed_history_before_independent_lookup(self):
        raw = replace(product("mercadolivre", LISTING, ID), price=1)
        p = provider_product(row(), NOW)
        collected, counts = verify_search([raw], self.cfg, self.store, object(), lookup=lambda *_:p, now=NOW)
        self.assertEqual(collected, [p])
        self.assertEqual(counts["ml_verified"], 1)
        rejected, counts = verify_search([raw], self.cfg, self.store, object(), lookup=lambda *_:None, now=NOW)
        self.assertEqual(rejected, [])
        self.assertEqual(counts["ml_without_evidence"], 1)
        self.assertEqual(verify_search([raw], self.cfg, self.store, None)[0], [])

    def test_regular_price_still_builds_history_and_rate_limit_pauses(self):
        normal = provider_product(row() | {"original_price": 50}, NOW)
        self.assertEqual(merge_verified([normal], self.cfg, NOW)[0], [normal])
        samples = [replace(product("mercadolivre", LISTING.replace("123456789", str(i)), "MLB"+str(i)))
                   for i in range(100, 103)]
        lookup = Mock(side_effect=HttpError(403))
        verified, counts = verify_search(samples, self.cfg, self.store, object(), lookup=lookup, now=NOW)
        self.assertEqual(verified, [])
        self.assertEqual(counts["ml_access_paused"], 1)
        self.assertEqual(lookup.call_count, 1)

    def test_rotation_and_budget(self):
        samples = [replace(product("mercadolivre", LISTING.replace("123456789",str(i)), "MLB"+str(i)))
                   for i in range(100,105)]
        lookup = Mock(return_value=None)
        verify_search(samples, self.cfg, self.store, object(), lookup=lookup, now=NOW)
        verify_search(samples, self.cfg, self.store, object(), lookup=lookup, now=NOW)
        self.assertEqual([c.args[0] for c in lookup.call_args_list], ["MLB100","MLB101","MLB102","MLB103"])

    def test_conflicting_observations_and_access_status(self):
        p = provider_product(row(), NOW)
        result, counts = merge_verified([p, replace(p, price=1)], self.cfg, NOW)
        self.assertEqual(result, [])
        self.assertEqual(counts["ml_conflicts"], 1)
        flags = status(self.cfg)
        self.assertTrue(flags["publication_configured"])
        self.assertFalse(flags["live_verified"])
        self.assertNotIn("secret", json.dumps(flags))
        self.assertFalse(status(Settings(v23_enabled=True))["collection_configured"])

    def test_missing_variant_metadata_or_auth_does_not_become_verified(self):
        auth = Mock()
        auth.header.return_value = {}
        fetch = Mock()
        self.assertIsNone(ml_item(ID, LISTING, auth, fetch=fetch, now=NOW))
        fetch.assert_not_called()
        auth.header.return_value = {"Authorization":"Bearer fixture"}
        missing = item()
        del missing["variations"]
        self.assertIsNone(ml_item(ID, LISTING, auth, fetch=lambda *a,**k:missing, now=NOW))

    def test_converter_receives_no_call_in_diagnostic(self):
        p = provider_product(row(),NOW)
        lookup, send = Mock(), Mock()
        builder = Builder(self.cfg,self.store,diagnostic=True,ml_auth=object(),lookup=lookup,send=send)
        self.assertFalse(builder.build(p).tracked)
        lookup.assert_not_called()
        send.assert_not_called()

if __name__ == "__main__":
    unittest.main()
