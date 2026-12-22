"""Dois cliques: encerra o admin da KW PROMOS (porta 8443).

So encerra o processo Python escutando na 8443 -- se quem estiver
na porta nao for Python, nao mexe. Sem console, sem janela.
"""
import os
import re
import subprocess


def pids_na_porta(texto_netstat: str, porta: int = 8443) -> list[int]:
    """PIDs em LISTENING na porta, da saida do netstat -ano."""
    pids = []
    for linha in (texto_netstat or "").splitlines():
        partes = linha.split()
        if len(partes) < 5 or partes[0].upper() != "TCP":
            continue
        if not partes[1].endswith(f":{porta}"):
            continue
        if partes[3].upper() != "LISTENING":
            continue
        if partes[4].isdigit() and int(partes[4]) not in pids:
            pids.append(int(partes[4]))
    return pids


def _saida(comando: list[str]) -> str:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) \
        if os.name == "nt" else 0
    resultado = subprocess.run(
        comando, capture_output=True, text=True, timeout=30,
        creationflags=flags)
    return resultado.stdout or ""


def eh_python(pid: int) -> bool:
    saida = _saida(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
    return bool(re.search(r'"pythonw?\.exe"', saida, re.I))


def encerrar_admin(porta: int = 8443) -> list[int]:
    """Encerra o Python da porta; devolve os PIDs encerrados."""
    if os.name != "nt":
        return []
    encerrados = []
    for pid in pids_na_porta(_saida(["netstat", "-ano", "-p", "TCP"]), porta):
        if not eh_python(pid):
            continue
        _saida(["taskkill", "/PID", str(pid), "/T", "/F"])
        encerrados.append(pid)
    return encerrados


if __name__ == "__main__":
    encerrar_admin()
