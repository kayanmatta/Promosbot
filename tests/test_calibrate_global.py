import csv
import io
import json
import random
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from config import Settings
from shopee_discovery import Routes
from tools import calibrate_global as sample


class Calibration(unittest.TestCase):
    def synthetic(self):
        pool = {}
        for i, group in enumerate([*sample.GROUPS, "alerta", "fora_pista", "fora_controle"]):
            for j in range(48):
                ref = "s%020x" % (i * 100 + j)
                row = dict.fromkeys(sample.COLUMNS, "")
                row.update(ref=ref, categoria=sample.OUT if group.startswith("fora") else "cat" + str(j % 7),
                           prioridade=group, _hint=group == "fora_pista", familia="fam" + str(j % 9),
                           preco_BRL=str(j*10), titulo="Item", qualidade="31", etapa="REVISAO",
                           risco_variante="1" if group == "alerta" else "0",
                           condicao="novo_declarado", motivos="preco_sem_opcao" if group == "alerta" else "",
                           _data={"title":"Item", "shop_name":ref}, descoberta="excluido",
                           regra_promocoes="fora da consulta", regra_achadinhos="fora do tema")
                pool[ref] = row
        return pool

    def test_seed_and_quota(self):
        data = self.synthetic()
        a = sample.choose(data, random.Random(42))
        self.assertEqual(a, sample.choose(dict(reversed(list(data.items()))), random.Random(42)))
        self.assertNotEqual(a, sample.choose(data, random.Random(43)))
        self.assertEqual(len(set(r["ref"] for r in a)), 200)
        for i in range(1, 11):
            block = sample.block_rows(a, i)
            self.assertEqual(Counter(map(sample.stratum, block)), {
                **dict.fromkeys(sample.GROUPS, 3), "alerta":4, "fora_pista":2, "fora_controle":2})

    def test_no_fill(self):
        with self.assertRaises(ValueError):
            sample.choose({}, random.Random(42))

    def test_routes(self):
        cfg = Settings()
        routes = Routes(cfg, "hibrido")
        row = dict(title="Creme corporal", price="50", item_rating="5", product_link="https://example.invalid",
                   global_category1="Beauty")
        self.assertEqual(sample.route(row, routes, cfg), ("excluido", "fora da consulta", "fora do tema"))
        row["title"] = "Fone Bluetooth"
        self.assertEqual(sample.route(row, routes, cfg)[1], "categoria")
        row["global_category1"] = "Audio"
        self.assertEqual(sample.route(row, routes, cfg)[0], "promocoes")
        row["title"] = "Organizador de cozinha"
        self.assertEqual(sample.route(row, routes, cfg)[0], "achadinhos")
        row["item_rating"] = "2"
        self.assertEqual(sample.route(row, routes, cfg)[1:], ("nota abaixo de SHOPEE_MIN_RATING",)*2)

    def test_export(self):
        r = next(iter(self.synthetic().values()))
        r["_data"].update(title="https://example.invalid/secret", price="100", like="999")
        r.update(preco_BRL="50.00", motivos="autenticidade_pendente qualidade_nao_comprovada")
        record = sample.export(r, 1, 42)
        self.assertNotIn("secret", str(record))
        self.assertEqual(record["motivos"], r["motivos"])
        self.assertEqual(record["preco_original_BRL"], "100.00")
        self.assertEqual(record["curtidas"], "999")
        self.assertFalse(record["vendas"])
        self.assertFalse(any(record.get(k) for k in sample.HUMAN))
        self.assertEqual(record["qualidade_documental"], "31")

    def test_archive(self):
        with TemporaryDirectory() as folder, patch.object(sample, "ROOT", Path(folder)), patch("sys.stdout", io.StringIO()):
            path = Path(folder) / "scores.csv"
            rows = sample.choose(self.synthetic(), random.Random(42))
            with path.open("w", encoding="utf8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=sample.FIELDS, delimiter=";")
                writer.writeheader()
                for i, row in enumerate(rows, 1):
                    values = sample.export(row, i, 42)
                    if i == 1:
                        values.update(desejabilidade="alta")
                    writer.writerow(values)
            sample.archive(path, "A")
            doc = json.loads(next(Path(folder).glob("*.jsonl")).read_text(encoding="utf8"))
            self.assertFalse(doc["verified"])
            self.assertIsNone(doc["human"]["autenticidade"])
            self.assertIsNone(doc["human"]["qualidade"])
            self.assertEqual(doc["human"]["desejabilidade"], "alta")
