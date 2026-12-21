"""Dois cliques: liga o admin existente da KW PROMOS e abre a aba Automacao."""
import socket
import subprocess
import time
import webbrowser
from pathlib import Path

PASTA = Path(r"C:\Users\Kayan\Documents\promo-sistema\promos")
URL = "https://127.0.0.1:8443/automacao"


def no_ar() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8443), timeout=1):
            return True
    except OSError:
        return False


if not no_ar():
    python = PASTA / "admin" / ".venv" / "Scripts" / "python.exe"
    subprocess.Popen([str(python), "-m", "admin", "serve"], cwd=PASTA)
    for _ in range(30):
        if no_ar():
            break
        time.sleep(1)
webbrowser.open(URL)
