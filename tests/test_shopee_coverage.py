import csv
import gzip
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import main
from shopee_coverage import Budget, analyze
from tests.test_shopee_discovery import HEADER, row


class CoverageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def feed(self, name, rows):
        path = self.root / name
        raw = ("\n".join([HEADER, *rows]) + "\n").encode()
        path.write_bytes(gzip.compress(raw) if name.endswith(".gz") else raw)
        return path

    def test_overlap_and_provenance(self):
        one = row(1, "Organizador modular")
        two = row(2, "Luminária nova")
        a = self.feed("a.csv", [one, one, two])
        b = self.feed("b.csv.gz", [two, one])
        result = analyze([a, b])
        self.assertEqual(result["arquivos"]["F1"]["duplicados"], 1)
        self.assertEqual(result["interseções"]["F1/F2"], 2)
        self.assertEqual(result["únicos"], 2)
        self.assertEqual(sum(result["decisões"].values()), 2)
        self.assertEqual(result["decisões"]["APPROVED"], 0)
        self.assertEqual(len(result["amostras"]), 2)
        self.assertEqual(result["amostras"][0]["arquivos"], ["F1", "F2"])
        self.assertEqual(result["amostras"], analyze([b, a])["amostras"])

    def test_conflicting_price(self):
        files = [self.feed(str(n)+".csv", [row(1, "Organizador", sale=n)]) for n in (20, 30)]
        result = analyze(files)
        self.assertEqual(result["conflitos"], 1)
        self.assertEqual(result["decisões"]["REJECTED"], 1)
        self.assertFalse(result["amostras"])

    def test_isolation_and_privacy(self):
        bad = self.root / "SECRET.csv"
        bad.write_text("invalid", encoding="utf8")
        good = self.feed("ok.csv", [row(1, "Organizador SECRET")])
        with patch("main.Settings.from_env", side_effect=AssertionError), \
                patch("main.SeenStore", side_effect=AssertionError), \
                patch("collectors._request", side_effect=AssertionError), \
                patch("main.build_channels", side_effect=AssertionError), redirect_stdout(io.StringIO()) as log:
            self.assertEqual(main.main(["--shopee-coverage", str(bad), str(good)]), 1)
        self.assertIn("erro", json.loads(log.getvalue())["arquivos"]["F1"])
        self.assertEqual(json.loads(log.getvalue())["únicos"], 1)
        for private in ("SECRET", "https://", str(self.root)):
            self.assertNotIn(private, log.getvalue())

    def test_limits(self):
        path = self.feed("ok.csv.gz", [row(1, "Fone T90")])
        for budget in (Budget(raw=3), Budget(expanded=3), Budget(rows=0), Budget(deadline=0)):
            self.assertIn("erro", analyze([path], budget=budget)["arquivos"]["F1"])
        self.assertIn("erro", analyze([path, path], budget=Budget(rows=1))["arquivos"]["F2"])
        with self.assertRaises(ValueError):
            analyze([path]*9)
        with patch("pathlib.Path.open", side_effect=AssertionError):
            for unsafe in ("https://example.invalid/feed.csv", r"\\host\share\file.csv", "unauthorized.db"):
                self.assertIn("erro", analyze([unsafe])["arquivos"]["F1"])

    def test_opaque_and_explicit_data(self):
        path = self.root / "example.csv"
        with path.open("w", newline="", encoding="utf8") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADER.split(",") + ["global_item_attributes", "rating_count",
                                                   "description", "seller_reputation_pct", "image_link"])
            writer.writerow(row(1, "Organizador prático").split(",") +
                            ['[{"attr_id":123,"campo_2":"SECRET","status":1}]',
                             "48", "<p>metal</p>", "90", "https://example.org/x"])
        result = analyze([path])
        self.assertNotIn("SECRET", json.dumps(result))
        stats = result["arquivos"]["F1"]["distribuição"]
        self.assertEqual(stats["evidências"]["brand"], 0)
        self.assertEqual(stats["evidências"]["com_volume"], 1)
        self.assertEqual(stats["reputação_pct"]["declarada"], 1)
        self.assertEqual(stats["descrições"]["válida"], 1)
        self.assertIn("48 avaliações", result["amostras"][0]["avaliações"])

    def test_exclusive(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main.main(["--shopee-coverage", "sample.csv", "--telegram-test"])
