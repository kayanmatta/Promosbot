import gzip
import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import main
from coverage_stream import Budget, LocalLimits, MB
from shopee_coverage import analyze
from tests.test_shopee_discovery import HEADER, row


class StreamTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "SECRET_Shopee Oficial BR - token_12345678.csv"
        self.raw = ("\n".join([HEADER, row(1, "Luminária de mesa"), row(2, "Organizador")]) + "\n").encode()
        self.path.write_bytes(self.raw)

    def file(self, **kwargs):
        return analyze([self.path], **kwargs)["arquivos"]["F1"]

    def test_utf8_json_and_sanitized_progress(self):
        result = subprocess.run([sys.executable, "main.py", "--shopee-coverage", str(self.path),
                                 "--coverage-rows", "2"], capture_output=True, check=True)
        text = result.stdout.decode("utf-8")
        info = json.loads(text)
        self.assertEqual(info["estado"], "completa")
        self.assertEqual(info["arquivos"]["F1"]["nome"], "Shopee Oficial BR")
        self.assertIn("Luminária", text)
        self.assertIn(b"2 registros", result.stderr)
        for value in (b"SECRET", b"12345678", b"token", self.path.parent.name.encode()):
            self.assertNotIn(value, result.stderr + result.stdout)

    def test_partial_rows(self):
        result = analyze([self.path], limits=LocalLimits(rows=1))
        self.assertEqual(result["estado"], "parcial")
        f = result["arquivos"]["F1"]
        self.assertEqual(f["erro"], "registros_arquivo")
        self.assertEqual(f["estado"], "parcial")
        self.assertEqual(f["detalhe"]["limite"], 1)
        self.assertEqual(f["registros"], 1)

    def test_global_limits(self):
        for key, value, expected in [
            ("raw", 1, "tamanho_global"), ("expanded", 1, "expansao_global"),
            ("rows", 0, "registros_global"), ("index", 0, "memoria_indice"),
            ("deadline", 0, "tempo_global"),
        ]:
            with self.subTest(key=key):
                f = self.file(budget=Budget(**{key: value}))
                self.assertEqual(f["estado"], "malsucedida")
                self.assertEqual(f["erro"], expected)

    def test_timeout_and_allocation_failure(self):
        with patch("coverage_stream.time.monotonic", side_effect=[0, 0, 700, 701]):
            self.assertEqual(self.file()["erro"], "tempo_arquivo")
        with patch("shopee_coverage.measure", side_effect=MemoryError):
            self.assertEqual(self.file()["erro"], "memoria_insuficiente")

    def test_known_size_rejected_before_read(self):
        with self.path.open("wb") as stream:
            stream.truncate(198213822)
        with patch("pathlib.Path.open", side_effect=AssertionError):
            f = self.file(limits=LocalLimits(mib=64))
        self.assertEqual(f["erro"], "tamanho_arquivo")
        self.assertEqual(f["detalhe"]["observado"], 198213822)
        self.assertEqual(f["detalhe"]["limite"], 64 * MB)
        self.assertEqual(f["bytes_lidos"], 0)

    def test_gzip_and_parse_errors(self):
        for raw, expected in ((gzip.compress(self.raw)[:-4], "gzip_invalido"),
                              (b"\xffinvalid", "codificacao_utf8"),
                              (b"invalid\n", "parsing_csv"),
                              (self.raw + b'"unterminated', "parsing_csv")):
            self.path.write_bytes(raw)
            self.assertEqual(self.file()["erro"], expected)
        self.path.write_bytes(gzip.compress(self.raw + (b"\n" * (2 * MB))))
        self.assertEqual(self.file()["erro"], "razao_gzip")

    def test_bounded_read_and_progress(self):
        self.path.write_bytes((HEADER+"\n").encode() + (row(1, "Organizador")+"\n").encode()*20000)
        reads = []
        original = Path.open

        def checked(path, *args, **kwargs):
            stream = original(path, *args, **kwargs)
            read = stream.read

            def limited(n=-1):
                self.assertTrue(0 < n <= 65536)
                reads.append(n)
                return read(n)
            stream.read = limited
            return stream

        progress = []
        with patch.object(Path, "open", checked):
            f = self.file(progress=progress.append)
        self.assertEqual(f["estado"], "completa")
        self.assertGreater(len(reads), 5)
        self.assertTrue(any("5000 registros" in line for line in progress))
        self.assertEqual(self.file(limits=LocalLimits(expanded_mib=1))["erro"], "expansao_arquivo")

    def test_cli_isolation(self):
        for args in (["--coverage-rows", "1"], ["--shopee-coverage", str(self.path), "--coverage-mib", "0"],
                     ["--shopee-coverage", str(self.path), "--coverage-seconds", "2000"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main.main(args)
