import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException
from storage import SeenStore
from .catalog import Catalog
from .pilot import Action, run
from .radar import Archive, Draft, save, archive
from .test_radar import FULL


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.catalog = Catalog(Path(tmp.name))
        self.fields = FULL | dict(cupom="", condicoes="", natureza="real", condicao="novo",
            disponibilidade="disponivel", prova_comercial="Documento local do produto e comparação",
            prova_afiliado="Link oficial conferido pelo operador")
        self.saved = {}
        self.edit()
        self.now = datetime.now(timezone.utc)

    def edit(self, **fields):
        self.fields.update(fields)
        self.saved = {k:v for k,v in save(self.catalog, Draft(**self.fields, **self.saved), "kayan").items()
                      if k in ("key", "revision")}

    def act(self, action, **changes):
        args = dict(market="shopee", destino="simulado", confirmado=True, disponivel=True, preco="129.99",
                    evidencia="Conferido no vendedor", variante="20cm", **self.saved)
        return run(self.catalog, Action(action=action, **(args | changes)), "kayan", now=self.now)

    def test_full_and_concurrent(self):
        self.assertNotIn("200,00", self.act("preview")["message"])
        self.act("approve")
        with ThreadPoolExecutor(3) as pool:
            states = list(pool.map(self.act, ["reserve"]*3))
        self.assertEqual([r["state"] for r in states], ["PROCESSING"]*3)
        self.assertIn("129,99", self.act("copy")["message"])
        self.act("copied")
        self.catalog = Catalog(self.catalog.path.parent)
        self.act("unknown")
        self.assertEqual(self.act("reserve")["state"], "UNKNOWN")
        with self.assertRaises(HTTPException):
            self.act("copy")
        with SeenStore(str(self.catalog.path.with_name("pilot.sqlite"))) as store:
            self.assertEqual(store.conn.execute("SELECT attempts,state FROM delivery_queue").fetchall(), [(1,"UNKNOWN")])

    def test_blockers(self):
        for changes in (dict(variante=""), dict(natureza="ficticia"), dict(afiliado=""), dict(cupom="PILOTO"),
                        dict(nome="Console PlayStation 4"), dict(condicao="usado"), dict(prova_comercial=""),
                        dict(nome="SSD 128GB", variante="256GB"), dict(prova_comercial="pendente")):
            original = self.fields.copy()
            self.edit(**changes)
            with self.subTest(changes=changes), self.assertRaises(HTTPException):
                self.act("approve")
            self.edit(**original)

    def test_coupon_and_simulated_receipt(self):
        self.edit(cupom="PILOTO", preco_cupom="110", condicoes="No Pix até amanhã para este item",
                  prova_cupom="Regulamento e aplicação na opção conferidos")
        preview = self.act("preview")["message"]
        for text in ("129,99", "110,00", "PILOTO", "No Pix"):
            self.assertIn(text, preview)
        self.act("approve")
        self.act("reserve")
        self.assertEqual(self.act("simulated")["state"], "SENT")
        self.assertEqual(self.act("preview")["reservation"], "SENT")

    def test_expiry_edit_archive(self):
        self.act("approve")
        self.now += timedelta(minutes=11)
        with self.assertRaises(HTTPException):
            self.act("reserve")
        self.act("approve")
        self.edit(preco="150")
        with self.assertRaises(HTTPException):
            self.act("reserve", preco="150")
        archive(self.catalog, Archive(market="shopee", **self.saved), "kayan")
        with self.assertRaises(HTTPException):
            self.act("reserve")

    def test_recheck_and_failure(self):
        for changes in (dict(preco="10"), dict(variante="30cm"), dict(disponivel=False)):
            self.act("approve")
            with self.assertRaises(HTTPException):
                self.act("reserve", **changes)
            with self.assertRaises(HTTPException):
                self.act("reserve")
        self.act("approve")
        self.act("reserve")
        self.assertEqual(self.act("failed")["state"], "FAILED")
        self.assertEqual(self.act("reserve")["state"], "FAILED")
