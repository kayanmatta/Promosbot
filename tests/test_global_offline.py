import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tests.test_shopee_discovery import HEADER, row
from tools.global_catalog import NAMES, PRIORITY, OUT, classify
from tools.global_offline import evidence, safe, simulate


class GlobalTest(TestCase):
    def test_36_groups(self):
        cases = [
            ("Audio", "Fone Bluetooth"), ("Women Shoes", "Tênis"),
            ("Beauty", "Perfume"), ("Beauty", "Sérum facial"), ("Sports & Outdoors", "Halteres"),
            ("Computers & Accessories", "Teclado gamer"), ("", "Notebook"),
            ("", "Mouse gamer"), ("", "Controle Xbox"), ("Mobile & Gadgets", "Power bank"),
            ("", "Carregador USB"), ("Home Appliances", "Air fryer"), ("", "Panela"),
            ("", "Secador de cabelo"), ("", "Mouse de escritório"), ("", "Webcam"),
            ("Audio", "Fone com fio"), ("", "Microfone"), ("", "Caixa de som bluetooth"),
            ("", "Faca de cozinha"), ("", "Barbeador elétrico"), ("", "Boné"),
            ("Pets", "Ração"), ("", "Notebook gamer"), ("", "Monitor"),
            ("", "SSD"), ("", "Placa de vídeo"), ("", "Console PS5"), ("", "Smartwatch"),
            ("", "Projetor"), ("", "Smartphone"), ("", "Tablet"), ("", "Furadeira"),
            ("", "Cadeira de escritório"), ("", "Robô aspirador"), ("Watches", "Relógio"),
        ]
        self.assertEqual(len(PRIORITY), 36)
        self.assertEqual(len(cases), len(PRIORITY))
        for (top, title), name in zip(cases, NAMES):
            with self.subTest(title=title):
                self.assertEqual(classify(dict(title=title, global_category1=top), "unknown")[0], name)

    def test_avoid_accessories(self):
        for title in ("Mouse feet para mouse gamer", "Forma de silicone para air fryer",
                      "Copo de reposição para liquidificador", "Fidget teclado gamer", "Capa para tablet"):
            self.assertEqual(classify(dict(title=title), "unknown")[0], OUT)
        self.assertEqual(classify(dict(title="Mouse"), "main")[0], OUT)

    def test_options(self):
        info, alerts = evidence(dict(title="Secador", model_ids="1|2", model_names="127V|220V|azul"))
        self.assertTrue(info["desalinhadas"])
        self.assertEqual(set(alerts), {"preco_sem_opcao", "opcoes_invalidas", "tensoes_multiplas"})
        self.assertEqual(info["condicao"], "desconhecida")
        self.assertFalse(info["pista_modelo"])

    def test_hints(self):
        attrs = [{"attr_id": k, "formatted_value": v} for k, v in (
            (100488, "Samsung"), (100413, "Novo"), (100465, "480GB"), (100323, "0V"),
            (100134, "Plastic"), (100942, "50x50"), (123, "marca falsa"))]
        info, _ = evidence(dict(title="Capa", global_item_attributes=json.dumps(attrs)))
        self.assertEqual(info["compatibilidade"], "samsung")
        self.assertEqual(info["condicao"], "novo_inferido")
        self.assertEqual(info["tensao"], "")
        self.assertEqual(info["capacidade"], "480GB")
        self.assertEqual(info["tamanho"], "50x50")
        self.assertEqual(info["material"], "plastic")

    def test_private(self):
        for title in ("=HYPERLINK(1)", "x@x.net", "https://example.invalid/private", "token canary"):
            self.assertEqual(safe(title), "(oculto)")
        self.assertFalse(safe("+1+1").startswith("+"))

    def batch(self, a, b, block=3):
        with TemporaryDirectory() as folder, patch("shopee_cache.open_request", side_effect=AssertionError), \
                patch("config.Settings.from_env", side_effect=AssertionError):
            paths = {}
            for name, data in (("br", a), ("oficial", b)):
                path = paths[name] = Path(folder) / (name + ".csv")
                path.write_text(data, encoding="utf-8")
            output = io.StringIO()
            report = simulate(paths, output, block)
            return report, list(csv.DictReader(io.StringIO(output.getvalue()), delimiter=";"))

    def test_merge_used_and_like(self):
        first = row(1, "Organizador de cozinha")
        r, items = self.batch(HEADER + "\n" + first,
                              HEADER + ",condition,like,shop_name\n" + first + ",Second hand,9000,private")
        self.assertEqual((r["unicos"], r["conflitos"]), (1, 0))
        self.assertEqual(items[0]["etapa"], "REJEITADO")
        self.assertEqual(items[0]["motivos"], "usado")
        self.assertNotIn("private", str(items))
        self.assertNotIn("9000", str(items))
        self.assertNotIn("https", str(items))

    def test_price_veto(self):
        first = HEADER + "\n" + row(1, "Organizador de cozinha")
        r, items = self.batch(first, first.replace(",50,", ",35,"))
        self.assertEqual(r["conflitos"], 1)
        self.assertEqual(items[0]["motivos"], "conflito_fontes")

    def test_over_500(self):
        data = [row(i, "Organizador de cozinha") for i in range(510)]
        r, items = self.batch("\n".join([HEADER, *data[:270]]), "\n".join([HEADER, *data[270:]]), 17)
        self.assertEqual(len(items), 510)
        self.assertEqual(sum(r["corte_padrao"].values()), 500)

    def test_review_only(self):
        first = row(1, "SSD 480GB").replace(",Casa,", ",Computers & Accessories,")
        second = row(2, "Perfume original").replace(",Casa,", ",Beauty,")
        r, items = self.batch(HEADER + ",condition\n" + first + ",New", HEADER + "\n" + second)
        self.assertEqual(r["etapa"]["REVISAO"], 2)
        self.assertIn("sem_historico_comparavel", items[0]["motivos"])
        self.assertIn("autenticidade_pendente", items[1]["motivos"])
