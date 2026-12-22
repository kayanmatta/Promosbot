"""Dois cliques: liga o admin da KW PROMOS sem console e abre o painel.

Invisivel: pythonw.exe do venv + CREATE_NO_WINDOW no Windows, nada
na barra de tarefas nem janela na frente. Saida do admin vai para
admin.log nesta pasta (diagnostico, sem segredo). Para encerrar,
dois cliques em DESLIGAR-ADMIN.pyw.
"""
import os
import socket
import subprocess
import time
import webbrowser
from pathlib import Path

PASTA = Path(__file__).resolve().parent
URL = "https://127.0.0.1:8443/automacao"
LOG = PASTA / "admin.log"


def no_ar(porta: int = 8443) -> bool:
    """Admin ja rodando? (porta respondendo)"""
    try:
        with socket.create_connection(("127.0.0.1", porta), timeout=1):
            return True
    except OSError:
        return False


def python_admin(pasta: Path = PASTA) -> Path:
    """pythonw.exe (sem console) do venv; python.exe de reserva."""
    scripts = pasta / "admin" / ".venv" / "Scripts"
    sem_console = scripts / "pythonw.exe"
    if sem_console.is_file():
        return sem_console
    return scripts / "python.exe"


def comando_admin(pasta: Path = PASTA) -> list[str]:
    return [str(python_admin(pasta)), "-m", "admin", "serve"]


def flags_criacao() -> int:
    """CREATE_NO_WINDOW no Windows; 0 nos outros sistemas."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) \
        if os.name == "nt" else 0


def subir_admin(pasta: Path = PASTA) -> bool:
    """Sobe o admin invisivel se ainda nao estiver no ar."""
    if no_ar():
        return False
    with open(pasta / "admin.log", "ab") as log:
        subprocess.Popen(
            comando_admin(pasta), cwd=pasta,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            creationflags=flags_criacao(), close_fds=True)
    for _ in range(30):
        if no_ar():
            break
        time.sleep(1)
    return True


def supervisionar(pasta: Path = PASTA) -> None:
    """Fica de vigia invisivel: admin caiu com pedido de reinicio
    (.kw-reiniciar) sobe de novo; com .kw-desligar, encerra tudo.
    E o jeito confiavel no Windows: quem religa e um processo que
    ja estava vivo, nao um filho do admin que esta morrendo."""
    while True:
        if no_ar():
            time.sleep(2)
            continue
        if (pasta / ".kw-desligar").exists():
            (pasta / ".kw-desligar").unlink(missing_ok=True)
            return
        (pasta / ".kw-reiniciar").unlink(missing_ok=True)
        subir_admin(pasta)
        time.sleep(2)


def main() -> None:
    subir_admin()
    if not os.environ.get("KW_ADMIN_SEM_ABRIR"):
        webbrowser.open(URL)
    supervisionar()


if __name__ == "__main__":
    main()
