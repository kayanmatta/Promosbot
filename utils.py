"""Utilitários compartilhados: preço em reais, HTTP com retry e redação de segredos."""
from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
from typing import Any, Callable

USER_AGENT = "promo-bot/1.0"
MAX_RETRY_WAIT = 60.0


class HttpError(Exception):
    def __init__(self, status: int, detail: str = "") -> None:
        super().__init__(f"HTTP {status}" + (f": {detail}" if detail else ""))
        self.status = status
        self.detail = detail


def parse_brl(value: Any) -> float | None:
    """Aceita 349.9, '349.90', '349,90', 'R$ 1.299,90'. Retorna None se não der para ler."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    text = re.sub(r"R\$|\s", "", str(value))
    if not text:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    return number if number > 0 else None


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def redact(text: str, secrets: list[str] | tuple[str, ...]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def _retry_after(exc: urllib.error.HTTPError, body: str, default: float) -> float:
    header = exc.headers.get("Retry-After") if exc.headers else None
    candidates = [header]
    try:
        candidates.append(json.loads(body).get("parameters", {}).get("retry_after"))
    except (ValueError, AttributeError):
        pass
    for value in candidates:
        try:
            if value is not None:
                return min(float(value), MAX_RETRY_WAIT)
        except (TypeError, ValueError):
            continue
    return default


def open_url(
    request: urllib.request.Request,
    *,
    timeout: float = 20,
    retries: int = 3,
    retry_ambiguous: bool = True,
    backoff: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    """Repete 429. Para envios, desative retry_ambiguous para evitar repetir após 5xx ou erro de rede."""
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "replace")[:300]
            except Exception:  # corpo ilegível: segue sem ele
                pass
            retryable = exc.code == 429 or (retry_ambiguous and exc.code >= 500)
            if not retryable or attempt == retries:
                raise HttpError(exc.code, body) from None
            sleep(_retry_after(exc, body, backoff * attempt))
        except (urllib.error.URLError, TimeoutError, OSError):
            if not retry_ambiguous or attempt == retries:
                raise
            sleep(backoff * attempt)
    raise RuntimeError("open_url: tentativas esgotadas")  # inalcançável


def fetch_json(url: str, headers: dict[str, str] | None = None, **kwargs: Any) -> Any:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})},
    )
    return json.loads(open_url(request, **kwargs).decode("utf-8"))


def fetch_bytes(url: str, **kwargs: Any) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    kwargs.setdefault("timeout", 60)
    return open_url(request, **kwargs)
