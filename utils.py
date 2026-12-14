"""Utilitários compartilhados: preço em reais, HTTP com retry e redação de segredos."""
from __future__ import annotations

import json
import math
import re
import time
import unicodedata
import urllib.error
import urllib.request
from email.utils import parsedate_to_datetime
from typing import Any, Callable

USER_AGENT = "promo-bot/1.0"
MAX_RETRY_WAIT = 60.0


class HttpError(Exception):
    def __init__(self, status: int, detail: str = "", retry_after: float = 0) -> None:
        super().__init__(f"HTTP {status}" + (f": {detail}" if detail else ""))
        self.status = status
        self.detail = detail
        self.retry_after = retry_after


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


def retry_after(header: str | None, body: str) -> float:
    """Segundos mínimos do provedor, inclusive data HTTP e parâmetros do Telegram."""
    waits = [0.0]
    try:
        value = json.loads(body).get("parameters", {}).get("retry_after")
    except (ValueError, AttributeError):
        value = None
    for raw in (header, value):
        if raw is None:
            continue
        try:
            seconds = float(raw)
        except (TypeError, ValueError, OverflowError):
            try:
                seconds = parsedate_to_datetime(str(raw)).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError, OSError):
                continue
        if math.isfinite(seconds):
            waits.append(seconds)
    return max(waits)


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
                body = exc.read(16384).decode("utf-8", "replace")
            except Exception:  # corpo ilegível: segue sem ele
                pass
            retryable = exc.code == 429 or (retry_ambiguous and exc.code >= 500)
            wait = retry_after(exc.headers.get("Retry-After") if exc.headers else None, body)
            if not retryable or attempt == retries:
                raise HttpError(exc.code, body[:300], wait) from None
            sleep(min(wait or backoff * attempt, MAX_RETRY_WAIT))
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
