import hashlib
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from .catalog import Catalog
from .discovery import Discovery, Search
from .radar import Draft, save
from .test_discovery import ENV, offer, response


class CoverageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.catalog = Catalog(self.root)
        self.api = Mock()
        self.service = Discovery(self.catalog, ENV, self.api, self.root)
        self.now = int(time.time())
        self.folder = self.root / "procedencia"
        self.folder.mkdir()

    def document(self, basis="variante_unica", condition="new", **changes):
        raw = b"documento de teste"
        digest = hashlib.sha256(raw).hexdigest()
        (self.folder / (digest+".bin")).write_bytes(raw)
        now = datetime.fromtimestamp(self.now, timezone.utc)
        proof = dict(checked=(now-timedelta(days=60)).isoformat(), expires=(now+timedelta(days=1)).isoformat(),
                     title=offer()["productName"], seller="Loja", shop_id="7", digest=digest,
                     relationship="loja_oficial", brand="Teste", condition=condition, price_basis=basis)
        if basis == "variante_unica":
            proof.update(model_id="101", model_name="Panela inox 20cm")
        (self.folder / "registro.json").write_text(json.dumps({"42": proof | changes}), encoding="utf8")

    def fetch(self, *items, at=None):
        self.api.return_value = response(list(items))
        with patch("admin.discovery.reserve"), patch("admin.discovery.time.time", return_value=at or self.now), \
                patch("admin.discovery.curate.previous_run", side_effect=AssertionError("exportação")):
            return self.service.fetch(Search(mode="popular") if len(items)>1 else Search(mode="item", term="42"))

    def current(self):
        return self.catalog.detail("shopee","42")

    def test_real_shape_unknowns_and_simultaneous(self):
        raw = offer(offerLink="")
        summary = self.fetch(raw, raw)["coverage"]
        self.assertEqual(summary["counts"]["coletados"],1)
        self.assertEqual(summary["counts"]["qualidade"],0)
        self.assertEqual(summary["counts"]["incompletos"],1)
        self.assertEqual(summary["counts"]["qualificadas"],0)
        self.assertEqual(summary["reasons"]["sem link de afiliado válido"],1)
        self.assertEqual(sum(summary["combinations"].values()),1)
        self.assertEqual(self.service.health()["coverage"]["counts"],summary["counts"])
        r = self.current()
        self.assertEqual((r["condicao"],r["tipo_preco"]),("desconhecida","anuncio_sem_vinculo"))
        self.assertFalse(r["publicavel"])
        self.assertFalse(r["preco_vinculado"])
        self.assertIn("opcao_nao_documentada",r["motivos"])
        self.assertFalse(self.service.info()["ml"])

    def test_documented_single_variant(self):
        self.document()
        self.fetch(offer())
        r = self.current()
        self.assertEqual((r["condicao"],r["tipo_preco"],r["ids_opcoes"]),
                         ("novo_declarado","variante_especifica","101"))
        self.assertEqual(r["fonte_condicao"],"documento")
        self.assertEqual(r["fundamento_procedencia"],"loja_oficial")
        self.assertTrue(r["preco_vinculado"])
        self.assertFalse(r["publicavel"])

    def test_no_options_needs_explicit_document(self):
        self.document("sem_variantes")
        self.fetch(offer())
        self.assertTrue(self.current()["preco_vinculado"])
        self.assertFalse(self.current()["ids_opcoes"])
        self.fetch(offer(priceMax=150),at=self.now+1)
        self.assertEqual(self.current()["tipo_preco"],"faixa_minimo")
        self.assertFalse(self.current()["preco_vinculado"])

    def test_used_and_refurbished(self):
        for offset, (condition, result) in enumerate((("used","usado"),("refurbished","recondicionado"))):
            self.document(condition=condition)
            self.fetch(offer(),at=self.now+offset)
            r = self.current()
            self.assertEqual((r["condicao"],r["decisao"]),(result,"rejeitados"))
            self.assertEqual(r["procedencia"],"contraditoria")

    def test_expired_or_mismatched_document(self):
        for offset, change in enumerate((dict(expires=datetime.fromtimestamp(self.now, timezone.utc).isoformat()),
                                          dict(shop_id="8"),dict(relationship="revogado"))):
            self.document(**change)
            self.fetch(offer(), at=self.now+offset)
            self.assertEqual(self.current()["condicao"],"desconhecida")
            self.assertFalse(self.current()["preco_vinculado"])

    def test_conditional_or_accessory(self):
        for offset, kind in enumerate(("acessorio","cupom","pagamento")):
            self.document(kind)
            self.fetch(offer(),at=self.now+offset)
            r = self.current()
            self.assertEqual(r["tipo_preco"],kind)
            self.assertFalse(r["preco_vinculado"])
            self.assertFalse(r["qualificada"])

    def test_admin_history_cutoff_and_same_timestamp(self):
        self.document()
        save(self.catalog, Draft(market="shopee",nome="Panela inox",anuncio="42",preco="700"),"kayan")
        for i in (31,6,5,4,3,2,1):
            self.fetch(offer(),at=self.now-i*86400)
        with self.catalog.db() as db:
            db.execute("""INSERT INTO history SELECT market,id,stamp,'copia',listing,variant,data FROM history
                       WHERE id='42' AND stamp=?""",(self.now-86400,))
            db.execute("""UPDATE history SET data=json_set(data,'$.origem','manual') WHERE stamp=?""",
                       (self.now-6*86400,))
        self.fetch(offer(priceMin="80",priceMax="80"))
        r = self.current()
        self.assertEqual((r["dias"],r["observacoes_historicas"]),(5,5))
        self.assertAlmostEqual(r["desconto_historico"],20)
        self.assertTrue(r["historico_suficiente"])
        self.fetch(offer(priceMin="80",priceMax="80"))
        self.assertEqual(self.current()["observacoes_historicas"],5)
        self.document(model_id="102")
        self.fetch(offer(),at=self.now+1)
        self.assertEqual(self.current()["dias"],0)

    def test_disagreeing_revisions_exclude_instant(self):
        self.document("sem_variantes")
        self.fetch(offer(), at=self.now-86400)
        self.fetch(offer(priceMin="70", priceMax="70"), at=self.now-86400)
        self.fetch(offer())
        self.assertEqual(self.current()["observacoes_historicas"], 0)

    def test_bad_financial_evidence(self):
        self.document()
        for i, (field,value) in enumerate((("moeda","USD"),("tipo_preco","cupom"),("loja_id","9"),
                                           ("preco_vinculado",0),("vetos","teste"),("condicao","usado")),1):
            stamp=self.now-86400*(7-i)
            self.fetch(offer(),at=stamp)
            with self.catalog.db() as db:
                db.execute("UPDATE history SET data=json_set(data,?,?) WHERE stamp=?",("$."+field,value,stamp))
        self.fetch(offer())
        self.assertEqual(self.current()["dias"],0)

    def test_veto_and_lower_bound(self):
        self.fetch(offer(sales="mais de 10 mil",productName="Console PlayStation 4"))
        r=self.current()
        self.assertIsNone(r["vendas"])
        self.assertIsNone(r["popularidade"])
        self.assertEqual(r["volume_informado"],10000)
        self.assertEqual(self.service.health()["coverage"]["counts"]["obsolescencia"],1)
