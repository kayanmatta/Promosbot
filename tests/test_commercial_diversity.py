from collections import Counter
from dataclasses import replace
import unittest

from commercial_diversity import order
from product_quality import identification, reviews
from storage import SeenStore
from tests.test_cycle import NOW, offer, settings, FakeChannel, run
from tests.test_admission import identified


class DiversityTests(unittest.TestCase):
    def setUp(self):
        self.store = SeenStore(":memory:")
        self.addCleanup(self.store.close)

    def select(self, products, themes=None, fail=()):
        consumed = set()
        selected = []
        for p, _, _ in order(self.store.conn, [(p, (), None) for p in products], consumed,
                             NOW, themes or {}, Counter()):
            if p.external_id not in fail:
                consumed.add(p.dedupe_key)
                selected.append(p.external_id)
        return selected

    def test_cross_category_equivalence(self):
        p = identified(1)
        other = replace(p, external_id="2", category_key="electronics")
        different = replace(other, external_id="3", identity=dict(p.identity, capacity="1 TB"))
        self.assertEqual(self.select([p, other, different]), ["1", "3"])
        self.assertEqual(self.select([p, other], fail={"1"}), ["2"])

    def test_unknowns_are_distinct(self):
        self.assertEqual(self.select([offer(1), offer(2)]), ["1", "2"])
        self.assertEqual(identification(offer(1)), ("modelo desconhecido", ()))

    def test_shared_hybrid(self):
        first = replace(offer(1), title="Fone T90")
        second = replace(offer(2), title="Fone A6s")
        third = replace(offer(3), title="Organizador doméstico")
        self.assertEqual(self.select([first, second, third], {first.dedupe_key: "setup"}), ["1", "3", "2"])
        self.assertEqual(self.select([first, second]), ["1", "2"])

    def test_recent(self):
        first = offer(1)
        run(settings(), [FakeChannel("teste")], self.store, [first])
        self.assertEqual(self.select([first, offer(2)]), ["2", "1"])

    def test_text_does_not_confirm_identity(self):
        for code in ("T90", "A6s", "ULT-667"):
            p = replace(offer(1), title="Fone " + code)
            self.assertEqual(identification(p), ("identificador textual", (code.upper(),)))
            self.assertEqual(identification(replace(p, title="Modelo " + code))[0], "modelo inferido")
            self.assertEqual(identification(replace(p, identity={"model": code}))[0], "modelo explícito da fonte")
            self.assertFalse(p.identity)

    def test_ratings(self):
        p = replace(offer(1), rating=5)
        self.assertIn("sem volume", reviews(p))
        self.assertIn("20 avaliações", reviews(replace(p, rating_count=20)))

    def test_batching(self):
        calls = []
        self.store.conn.set_trace_callback(calls.append)
        self.assertEqual(len(self.select([offer(i) for i in range(151)])), 151)
        self.assertEqual(len(calls), 2)
