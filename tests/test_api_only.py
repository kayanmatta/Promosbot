import io
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from coupon_publication import CouponPublication
from main import build_collectors, run_cycle
from storage import SeenStore
from tests.test_cycle import FakeChannel, NOW, settings, offer
from tools import shopee_curate as curate


class ApiOnlyTests(unittest.TestCase):
    def test_removed_network_commands(self):
        from contextlib import redirect_stderr
        from main import main
        for flag in ("--shopee-sources","--shopee-diagnose","--telegram-test"):
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()), patch("main.Settings.from_env",side_effect=AssertionError):
                main([flag])

    def test_no_legacy_download_even_with_urls(self):
        url = "https://example.org/data"
        cfg = settings(shopee_feed_url=url, generic_api_urls={"shopee":url}, awin_feeds={"shopee":url})
        for diagnostic in (True, False):
            self.assertNotIn("shopee", [c.source for c in build_collectors(cfg, diagnostic=diagnostic)])

    def test_legacy_queued_preserved_not_selected(self):
        store = SeenStore(":memory:")
        self.addCleanup(store.close)
        p = replace(offer(1), source="shopee", url="https://shopee.com.br/product/7/1")
        store.stage([(p,["tg"],NOW+timedelta(hours=1))],NOW)
        builder = Mock()
        run_cycle(settings(),[FakeChannel("tg")],builder,store,[],[],now=NOW,suspended_sources={"shopee"})
        builder.build.assert_not_called()
        self.assertEqual([x.external_id for x in store.load_backlog()],["1"])

    def test_no_csv_when_api_empty(self):
        with tempfile.TemporaryDirectory() as root, patch.object(curate.lab,"ROOT",Path(root)), \
                patch.object(curate.lab,"client"), patch.object(curate,"discover",return_value=({},set())), \
                patch.object(curate,"catalogs") as scan, patch.object(curate,"export") as export, \
                patch("sys.argv",["curate","--simulate","--real"]), redirect_stdout(io.StringIO()):
            self.assertEqual(curate.main(),1)
            scan.assert_not_called()
            export.assert_not_called()

    def test_coupon_requires_scope_option_and_evidence(self):
        data = dict(item="1",seller="2",variant="3",base=Decimal("40"),now=NOW)
        terms = CouponPublication("fixture","store","1","2","3",Decimal("40"),Decimal("36"),
                                  NOW,True,("retirada",),redemption="Resgatar na loja")
        self.assertTrue(terms.matches(**data))
        for change in (dict(applicable=False),dict(redemption=None),dict(expires=NOW),dict(seller="4"),
                       dict(variant="4"),dict(region="SP"),dict(base=Decimal("41")),dict(scope="unknown")):
            self.assertFalse(replace(terms,**change).matches(**data))
