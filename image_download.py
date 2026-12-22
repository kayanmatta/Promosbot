"""Baixa uma imagem para o worker via pipes. Não lê arquivos de configuração."""
import sys

from limits import InvalidContent, Limits
from utils import fetch_bytes


def download(url: str, cap: int, timeout: int) -> bytes:
    if Limits(image_bytes=cap, timeout_seconds=timeout).errors():
        raise InvalidContent("Limites inválidos")
    data = fetch_bytes(url, max_bytes=cap, timeout=timeout, retries=1)
    if not (data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"))
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
        raise InvalidContent("Formato de imagem inválido")
    # Post padronizado em todas as lojas: quadrada 1080x1080, fundo
    # branco, produto inteiro. Falhou/sem Pillow: foto original.
    try:
        from kw_imagem import quadrada_bytes
        padrao = quadrada_bytes(data)
    except Exception:
        padrao = None
    if padrao and len(padrao) <= cap:
        return padrao
    return data


if __name__ == "__main__":
    try:
        url = sys.stdin.buffer.read(8193)
        if len(url) > 8192:
            raise InvalidContent("URL longa demais")
        sys.stdout.buffer.write(download(url.decode(), int(sys.argv[1]), int(sys.argv[2])))
    except (OSError, ValueError):
        sys.exit(1)
