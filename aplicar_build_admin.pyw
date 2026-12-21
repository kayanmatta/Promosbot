"""Dois cliques: aplica o build novo do painel admin (extrai o ZIP em admin/web/out)."""
import ctypes
import zipfile
from pathlib import Path

PASTA = Path(r"C:\Users\Kayan\Documents\promo-sistema\promos")
ZIP = PASTA / "kw-admin-build.zip"
DESTINO = PASTA / "admin" / "web" / "out"

try:
    with zipfile.ZipFile(ZIP) as z:
        for nome in z.namelist():
            alvo = (DESTINO / nome).resolve()
            if not str(alvo).startswith(str(DESTINO.resolve())):
                raise ValueError(f"Caminho fora do destino: {nome}")
        z.extractall(DESTINO)
    ctypes.windll.user32.MessageBoxW(
        0, "Build do painel aplicado. Feche e reabra o KW Admin, depois abra a aba Automacao.",
        "KW PROMOS", 0x40)
except Exception as exc:
    ctypes.windll.user32.MessageBoxW(0, f"Erro ao aplicar o build: {exc}", "KW PROMOS", 0x10)
