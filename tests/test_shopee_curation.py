import csv
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from config import Settings
from shopee_curation import NAMES, api_row, diverse, evaluate, history_for, merge, policy, public_link
from shopee_curation import prioritize, query_candidates
from shopee_provenance import load_registry
from tools import shopee_curate as job


class CurationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.cfg = Settings(admission_mode="active")
        self.item = dict(itemId=42, shopId=7, shopName="Loja", productName="Panela para cozinha inox 20cm",
                         productLink="https://shopee.com.br/product/7/42", priceMin="100", priceMax="100",
                         imageUrl="https://down-br.img.susercontent.com/file/abc", ratingStar="4.9",
                         offerLink="https://s.shopee.com.br/ABC", sales=5000)
        self.row = dict(api_row(self.item, {}), condition="New", global_category1="Home & Living",
                        model_ids="101", model_names="Panela inox 20cm",
                        global_category2="Cozinha", description="Utensílio de aço inox para cozinhar em casa")

    def check(self, **changes):
        row = dict(self.row, **changes)
        return evaluate(row, self.cfg, self.now, {}, dict(self.item, productName=row["title"]))

    def test_obsolete(self):
        for name in ("PS4 Slim", "Play Station 3", "PS2", "PS One", "PSP", "PS Vita", "PS-4 Pro", "PlayStation IV"):
            self.assertEqual(policy("shopee", NAMES[27], name), "tecnologia_ultrapassada", name)
        self.assertIsNone(policy("shopee", NAMES[27], "Console PlayStation 5"))
        self.assertTrue(policy("shopee", NAMES[25], "Memória DDR3 8GB"))

    def test_calibration(self):
        for name in ("Mouse feet Logitech", "Forma silicone para air fryer",
                     "Copo de reposição liquidificador", "Teclado brinquedo Fidget"):
            self.assertEqual(self.check(title=name)["decisao"], "rejeitados")

    def test_category_and_marketplace(self):
        self.assertTrue(policy("shopee", NAMES[2], "Perfume contratipo"))
        self.assertTrue(policy("other", NAMES[2], "Perfume"))

    def test_wrong_main_product(self):
        for idx, name in [(26, "Liquidificador e processador gourmet"), (6, "Mouse USB para notebook"),
                          (31, "Mouse Bluetooth para tablet"), (3, "Organizador de maquiagem"),
                          (1, "Protetor de tênis para moto"), (2, "Expositor de perfumes"),
                          (24, "Smartwatch monitor de sono"), (19, "Porta talheres para facas"),
                          (27, "Volante de corrida Nintendo Switch"), (3, "Esponja de maquiagem")]:
            self.assertEqual(policy("shopee", NAMES[idx], name), "categoria_incompativel")
        self.assertIsNone(policy("shopee", NAMES[26], "Processador Ryzen 7"))

    def test_watch_without_discount(self):
        r = self.check()
        self.assertEqual(r["decisao"], "candidato")
        self.assertEqual(r["oportunidade"], "historico_insuficiente")
        self.assertIsNone(r["avaliacoes"])

    def test_catalogs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("br.csv", "oficial.csv"):
                (root / name).touch()
            self.assertEqual(len(job.catalogs(root, ["br.csv", "oficial.csv"])), 2)
            for name in ("br.csv", "../br.csv", "arquivo.db"):
                with self.assertRaises(job.lab.Stop):
                    job.catalogs(root, ["br.csv", name])

    def test_no_recovery_of_conflicts(self):
        blocked = set()
        results = job.classify_all({"42": self.row}, {}, {"42": dict(self.item, shopName="outra")},
                                   blocked, self.cfg, self.now, {}, {})
        self.assertFalse(results)
        self.assertEqual(blocked, {"42"})

    def test_generic_devices_not_approved(self):
        for title in ("Smartwatch S20 PRO Max", "Fone Bluetooth Y39", "Fone 5s Pro",
                      "SSD 120GB a 480GB", "Fone Bluetooth XT11"):
            self.assertNotEqual(self.check(title=title)["decisao"], "elegiveis")

    def test_sales_is_not_proof(self):
        r = self.check(title="Fone XT11 Bluetooth", price="999", sale_price="200", item_rating="5")
        self.assertNotEqual(r["decisao"], "elegiveis")
        self.assertIsNone(r["marca"])
        self.assertEqual(r["qualidade_produto"], "insuficiente")

    def test_conflicts(self):
        self.assertEqual(self.check(condition="Used")["decisao"], "rejeitados")
        self.item["priceMax"] = 150
        self.assertIn("preco_por_variante", self.check()["motivos"])
        with self.assertRaises(ValueError):
            merge(self.row, dict(self.item, shopName="outra"), {})

    def test_history(self):
        samples = {(self.now - timedelta(days=i)).isoformat(): 150 for i in range(6)}
        h = history_for(samples, self.now, 100)
        self.assertEqual(h.days, 5)
        self.assertTrue(h.sufficient)
        self.assertNotEqual(evaluate(self.row, self.cfg, self.now, samples, self.item)["decisao"], "elegiveis")

    def test_benign_options(self):
        for title, names, kind in (("Panela de cozinha inox", "Preto|Branco", "cor"),
                                   ("Tênis esportivo masculino", "39|40", "tamanho")):
            r = self.check(title=title, global_category1="", model_ids="1|2", model_names=names)
            self.assertEqual(r["variante"], kind)
            self.assertNotEqual(r["decisao"], "rejeitados")
            self.assertFalse(r["publicavel"] or r["preco_vinculado"])
        self.assertEqual(self.check(title="Secador de cabelo bivolt")["variante"], "bivolt")

    def test_ambiguous_options(self):
        for names, kind in (("128GB|256GB", "capacidade"), ("127V|220V", "voltagem"),
                            ("Aparelho|Cabo", "acessorio_ou_kit"), ("Pro|Base", "configuracao_indefinida")):
            r = self.check(model_ids="1|2", model_names=names)
            self.assertEqual((r["variante"], r["decisao"]), (kind, "revisao"))
            self.assertFalse(r["publicavel"] or r["preco_vinculado"])
        self.assertFalse(self.check(model_names="somente cabo")["preco_vinculado"])
        self.assertFalse(self.check(title="SSD Kingston 120 GB", model_names="480 GB")["preco_vinculado"])

    def test_unbound_prices_excluded_from_history(self):
        row = dict(self.row, model_ids="", model_names="")
        r = evaluate(row, self.cfg, self.now, {(self.now - timedelta(days=2)).isoformat(): 170}, self.item)
        self.assertEqual(r["dias"], 0)
        self.assertFalse(r["preco_vinculado"])
        self.assertEqual(prioritize({"42": r}), [])
        self.assertIn("procedencia_insuficiente", r["motivos"])

    def test_xt11_not_prioritized_even_with_sales(self):
        r = self.check(title="Fone Bluetooth XT11 sem fio", global_category1="Audio")
        self.assertIn("identificacao_tecnica_fraca", r["motivos"])
        self.assertFalse(r["candidato"] or r["publicavel"])
        self.assertEqual(prioritize({"42": r}), [])

    def test_shortlist_and_query(self):
        base = self.check()
        rows = {str(i): dict(base, id=str(i), nome=f"Panela inox {i}") for i in range(1, 62)}
        self.assertEqual(len(prioritize(rows)), 50)
        page = query_candidates(rows, priority=False, category="Panelas", limit=3)
        self.assertEqual((page["total"], len(page["items"])), (11, 3))
        self.assertNotIn("link", page["items"][0])
        self.assertEqual(query_candidates(rows, publishable=True)["total"], 0)
        with self.assertRaises(ValueError):
            query_candidates(rows, limit=101)

    @patch.object(job, "query")
    def test_legacy_backlog_is_not_resubmitted(self, query):
        r = self.check(model_names="Preto|Azul", model_ids="1|2")
        job.refresh(Mock(count=0, limit=50), {"42": r}, {}, {}, self.cfg, {}, {}, {"42": "", "43": ""})
        query.assert_not_called()

    def test_links(self):
        self.assertFalse(public_link("https://shopee.com.br.bad.org/foo"))
        self.assertFalse(public_link("https://evil.org/foo", True))
        self.assertNotIn("token", public_link(self.item["productLink"] + "?token=x"))
        with self.assertRaises(ValueError):
            api_row(dict(self.item, itemId=999), {})

    def test_dedup(self):
        r = self.check()
        self.assertEqual(diverse([r, r], 50), [r])
        self.assertEqual(diverse([], 50), [])

    def test_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "curadoria_1"
            job.export(folder, {"42": self.check()}, {}, {}, {})
            with (folder / "elegiveis.csv").open(encoding="utf-8-sig") as f:
                self.assertEqual(list(csv.DictReader(f, delimiter=";")), [])
            self.assertIn("42", job.previous_run(Path(tmp))[0])
            report = job.review_sample(folder, folder)
            self.assertEqual(report["monitorar"]["total"], 1)
            self.assertEqual(report["elegiveis"]["total"], 0)
        self.assertTrue(job.cell("=formula").startswith("'"))
        self.assertNotIn("secret", job.cell("https://example.org/secret"))

    @patch.object(job, "query", return_value=[[]])
    def test_failed_refresh(self, query):
        c = Mock(count=0, limit=2)
        r = self.check()
        job.refresh(c, {"42": r}, {}, {}, self.cfg, {}, {}, {})
        self.assertEqual(r["decisao"], "revisao")

    def document(self, folder, **changes):
        data = b"comprovante sintetico"
        digest = hashlib.sha256(data).hexdigest()
        record = dict(shop_id="7", seller="Loja", brand="Exemplo", title=self.row["title"],
                      relationship="fabricante", checked=(self.now - timedelta(days=1)).isoformat(),
                      expires=(self.now + timedelta(days=1)).isoformat(), digest=digest)
        record.update(changes)
        path = folder / (digest + ".bin")
        path.write_bytes(data)
        (folder / "registro.json").write_text(json.dumps({"42": record}), encoding="utf-8")
        return path

    def assess_origin(self, **changes):
        with tempfile.TemporaryDirectory() as tmp:
            self.document(Path(tmp), **changes)
            return evaluate(self.row, self.cfg, self.now, {}, self.item, registry=load_registry(Path(tmp)))

    def test_documented_does_not_approve(self):
        for kind in ("fabricante", "loja_oficial", "revendedor_autorizado"):
            r = self.assess_origin(relationship=kind)
            self.assertEqual(r["procedencia"], "verificavel")
            self.assertFalse(r["publicavel"])
            self.assertIn("historico_insuficiente", r["motivos"])
            self.assertNotIn("procedencia_insuficiente", r["motivos"])
            self.assertIsNone(r["marca"])

    def test_verified_still_needs_price_quality_and_revalidation(self):
        history = {(self.now - timedelta(days=i)).isoformat(): 150 for i in range(1, 17)}
        stamp = int(self.now.timestamp())
        item = dict(self.item, periodStartTime=stamp - 60, periodEndTime=stamp + 300)
        row = dict(self.row, rating_count="40")
        with tempfile.TemporaryDirectory() as tmp:
            self.document(Path(tmp))
            registry = load_registry(Path(tmp))
            result = evaluate(row, self.cfg, self.now, history, item, registry=registry)
            self.assertTrue(result["publicavel"])
            self.assertFalse(evaluate(row, self.cfg, self.now, history, item)["publicavel"])
            for changed in (dict(item, priceMax="110"), dict(item, periodEndTime=stamp - 1),
                            dict(item, offerLink="")):
                fresh = merge(row, changed, {})
                self.assertFalse(evaluate(fresh, self.cfg, self.now, history, changed, registry=registry)["publicavel"])

    def test_badge_sales_and_rating_are_insufficient(self):
        self.item.update(shopType=[1], sales=99999, ratingStar=5)
        r = self.check()
        self.assertEqual((r["procedencia"], r["publicacao"]), ("insuficiente", "revisao"))
        self.assertEqual(query_candidates({"42": r}, provenance="insuficiente")["total"], 1)
        self.assertEqual(self.assess_origin(expires=self.now.isoformat())["procedencia"], "insuficiente")
        self.row["condition"] = ""
        self.assertEqual(self.assess_origin()["procedencia"], "insuficiente")

    def test_conflicts_block(self):
        r = evaluate(self.row, self.cfg, self.now, {}, dict(self.item, productName="Outro produto"))
        self.assertEqual(r["procedencia"], "contraditoria")
        for changes in ({"relationship": "revogado"}, {"shop_id": "8"}, {"seller": "Outra"},
                        {"title": "Panela diferente"}):
            r = self.assess_origin(**changes)
            self.assertEqual((r["procedencia"], r["publicacao"]), ("contraditoria", "bloqueada"))
            self.assertFalse(r["candidato"])
        self.row.update(condition="Used")
        self.assertEqual(self.assess_origin()["procedencia"], "contraditoria")

    def test_document_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(load_registry(folder), {})
            self.document(folder).write_bytes(b"alterado")
            with self.assertRaises(ValueError):
                load_registry(folder)
            self.document(folder, relationship="selo")
            with self.assertRaises(ValueError):
                load_registry(folder)

    @patch.object(job, "query")
    def test_changed_seller_blocks_refresh(self, query):
        query.return_value = [[dict(self.item, shopName="Novo vendedor")]]
        r = self.check()
        job.refresh(Mock(count=0, limit=2), {"42": r}, {"42": self.row}, {}, self.cfg, {}, {}, {})
        self.assertEqual((r["procedencia"], r["publicacao"]), ("contraditoria", "bloqueada"))

    def test_watch_limit_is_not_radar_limit(self):
        base = self.check()
        rows = {str(i): dict(base, id=str(i), nome=f"Panela inox {i}") for i in range(1, 62)}
        self.assertEqual(len(prioritize(rows, 60)), 60)
        self.assertEqual(len(prioritize(rows, 0)), 0)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "curadoria_1"
            job.export(folder, rows, {}, {}, {}, watch_limit=3)
            self.assertEqual(len(job.previous_run(Path(tmp))[0]), 3)
            self.assertEqual(len((folder / "candidatos.jsonl").read_text(encoding="utf-8").splitlines()), 61)

    @patch.object(job, "query")
    def test_refresh(self, query):
        query.return_value = [[self.item]]
        history = {}
        job.refresh(Mock(count=0, limit=2), {"42": self.check()}, {"42": self.row},
                    {}, self.cfg, history, {}, {})
        self.assertEqual(len(history), 1)
