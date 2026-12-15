"""Dois corpos HTTP sintéticos do tamanho dos arquivos informados. Sem rede."""
import json
import platform
from contextlib import ExitStack
from tempfile import TemporaryFile
from unittest.mock import patch

from config import Settings
from shopee_multi import MultiFeed
from shopee_status import inspect_sources
from tests.test_shopee_discovery import HEADER, row


def make_file(stream, start, count, target):
    stream.write((HEADER + ",description\n").encode())
    for index in range(count):
        key = start + index
        title = "Organizador de cozinha" if key % 20 == 0 else "Artigo comum"
        data = row(key, title, sale="35" if start and key < 10000 else "")
        size = (target - stream.tell()) // (count - index)
        stream.write((data + ",").encode().ljust(size - 1, b"x") + b"\n")
    assert stream.tell() == target
    stream.seek(0)
    stream.status = 200
    stream.headers = {"Content-Length": str(target)}
    return stream


def main():
    cfg = Settings.from_env({"SHOPEE_FEEDS": """[
        {"id":"br","url":"https://example.invalid/a"},
        {"id":"oficial","url":"https://example.invalid/b"}]""",
        "COLLECT_INTERVAL":"0", "COLLECT_SECONDS":"300"}, dotenv=None)
    with ExitStack() as stack:
        files = [make_file(stack.enter_context(TemporaryFile()), *spec)
                 for spec in [(0, 10000, 22249357), (9524, 100000, 198213822)]]
        source = MultiFeed(cfg, "hibrido")
        stack.callback(source.close)
        with patch("shopee_cache.open_request", side_effect=files):
            result = inspect_sources(source)
            print(platform.system(), platform.python_version(), json.dumps(result))
            assert result["stats"]["unicos"] == 109524
            assert result["stats"]["conflitos"] == 476
            assert result["stats"]["aceitos"] == 500
            warm = inspect_sources(source)
            print("cache", warm["seconds"])
            assert all(r["bytes"] == 0 for r in warm["sources"].values())
            assert warm["stats"] == result["stats"]


if __name__ == "__main__":
    main()
