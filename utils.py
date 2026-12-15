"""Utilitários compartilhados: preço em reais, HTTP com retry e redação de segredos."""
from __future__ import annotations

from contextvars import ContextVar, copy_context
from collection_budget import active, Exhausted
from urllib.parse import quote, quote_plus
import json
import math
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import Future, TimeoutError as FutureTimeout
from email.utils import parsedate_to_datetime
from typing import Any, Callable

from limits import InvalidContent, bounded_read, limits, remaining
from outbound import open_request, parse_url

USER_AGENT = "promo-bot/1.0"
MAX_RETRY_WAIT = 60.0


class HttpError(Exception):
    def __init__(self, status: int, detail: str = "", retry_after: float = 0) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status
        self.detail = ""  # O corpo pode ecoar credenciais.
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


oauth_tokens: ContextVar[tuple[str, ...]] = ContextVar("oauth_tokens", default=())


def redact(text: str, secrets: list[str] | tuple[str, ...] = ()) -> str:
    text = re.sub(r"(?i)https?://[^\s<>\"']+", "***", text)
    values = set()
    for value in (*secrets, *oauth_tokens.get()):
        if isinstance(value, str) and value:
            values.update((value, quote(value, safe=""), quote_plus(value)))
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, "***")
    text = re.sub(r"(?i)\bbearer\s+\S+", "Bearer ***", text)
    return re.sub(
        r"""(?ix)(\b(?:access_token|refresh_token|client_secret|api[_-]?key|password|token|signature)
            ["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s&,;]+)""", r"\1***", text,
    )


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


# Limita também a espera por DNS e cabeçalhos, que podem bloquear antes do primeiro read.
_slots = threading.BoundedSemaphore(4)


def _download(request, deadline: float, cap: int, evolution: str | None) -> bytes:
    result = Future()

    def transfer():
        try:
            try:
                options = {"evolution": evolution} if evolution is not None else {}
                with open_request(request, timeout=remaining(deadline), **options) as response:
                    data = bounded_read(response, cap, deadline)
            except urllib.error.HTTPError as exc:
                with exc:
                    try:
                        body = bounded_read(exc, min(cap, 16384), deadline).decode("utf-8", "replace")
                    except (InvalidContent, OSError):
                        body = ""
                    wait = retry_after(exc.headers.get("Retry-After") if exc.headers else None, body)
                    raise HttpError(exc.code, retry_after=wait) from None
            result.set_result(data)
        except Exception as exc:
            result.set_exception(exc)
        finally:
            _slots.release()

    if not _slots.acquire(blocking=False):
        raise TimeoutError("Limite de conexões pendentes")
    threading.Thread(target=copy_context().run, args=(transfer,), daemon=True).start()
    try:
        return result.result(timeout=remaining(deadline))
    except FutureTimeout:
        raise TimeoutError("Prazo total de download excedido") from None


def open_url(
    request: urllib.request.Request,
    *,
    timeout: float = 20,
    max_bytes: int | None = None,
    evolution: str | None = None,
    retries: int = 3,
    retry_ambiguous: bool = True,
    backoff: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    """Repete 429. Para envios, desative retry_ambiguous para evitar repetir após 5xx ou erro de rede."""
    policy = limits.get()
    deadline = time.monotonic() + min(timeout, policy.timeout_seconds)
    cap = policy.json_bytes if max_bytes is None else max_bytes
    budget = active.get()
    if budget:
        deadline = min(deadline, time.monotonic() + budget.end - budget.clock())
    for attempt in range(1, retries + 1):
        if budget:
            budget.request()
        remaining(deadline)
        try:
            return _download(request, deadline, cap, evolution)
        except HttpError as exc:
            if budget and exc.retry_after:
                budget.resume = max(budget.resume, budget.clock() + exc.retry_after)
                if exc.retry_after >= remaining(deadline):
                    raise
            retryable = exc.status == 429 or (retry_ambiguous and exc.status >= 500)
            if budget and budget.requests >= budget.policy.requests:
                raise
            if not retryable or attempt == retries:
                raise
            wait = min(exc.retry_after or backoff * attempt, MAX_RETRY_WAIT)
        except Exhausted:
            raise
        except (urllib.error.URLError, TimeoutError, OSError):
            if budget and budget.requests >= budget.policy.requests:
                raise
            if not retry_ambiguous or attempt == retries:
                raise
            wait = backoff * attempt
        if wait >= remaining(deadline):
            raise TimeoutError("Prazo insuficiente para repetir a consulta")
        sleep(wait)
    raise RuntimeError("open_url: tentativas esgotadas")  # inalcançável


def fetch_json(url: str, headers: dict[str, str] | None = None, **kwargs: Any) -> Any:
    parse_url(url)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})},
    )
    return json.loads(open_url(request, **kwargs).decode("utf-8"))


def fetch_bytes(url: str, **kwargs: Any) -> bytes:
    parse_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    kwargs.setdefault("timeout", 60)
    kwargs.setdefault("max_bytes", limits.get().feed_bytes)
    return open_url(request, **kwargs)
