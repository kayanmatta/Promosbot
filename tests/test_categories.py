import unittest
from dataclasses import replace

from categories import classify
from collectors import MercadoLivreCollector
from storage import SeenStore, _deserialize_product
from tests.test_cycle import offer, run, settings, FakeChannel


class Categories(unittest.TestCase):
    def test_accent_and_boundaries(self):
        self.assertEqual(classify("PLACA-MÃE"), "hardware")
        self.assertEqual(classify("Mousepad"), "other")
        self.assertEqual(classify("Capa para celular"), "other")

    def test_ambiguous_or_unknown(self):
        self.assertEqual(classify("Notebook com SSD"), "other")
        self.assertEqual(classify("Kit", "Desconhecida"), "other")

    def test_source_wins(self):
        self.assertEqual(classify("Notebook", "PERIFERICOS"), "peripherals")

    def test_ml_source_and_queue(self):
        item = dict(id="1", title="Furadeira", price=10, category_id="fixture",
                    permalink=offer(1).url)
        product, = MercadoLivreCollector(["q"], fetch=lambda *_: {"results": [item]}).collect()
        with SeenStore(":memory:") as db:
            db.save_backlog([product])
            restored, = db.load_backlog()
            self.assertEqual((restored.category, restored.source_category_id, restored.category_key),
                             (None, "fixture", "tools"))

    def test_old_payload(self):
        item = _deserialize_product('{"source":"x","external_id":"x","title":"Cortina","price":1,"url":"x"}')
        self.assertEqual(item.category_key, "home")

    def test_distribution_on_normalized_category(self):
        products = [replace(offer(i), title=t, category_key=None)
                    for i, t in enumerate(["Mouse", "Teclado", "Smartphone"])]
        with SeenStore(":memory:") as db:
            report, _ = run(settings(max_per_category_per_cycle=1), [FakeChannel("tg")], db, products)
            self.assertEqual(report.posted, 2)
