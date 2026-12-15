"""Orçamentos por execução. Em bytes, salvo o prazo em segundos."""
from __future__ import annotations

import gzip
import io
import time
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Limits:
    json_bytes: int = 4 << 20
    feed_bytes: int = 16 << 20
    expanded_bytes: int = 64 << 20
    image_bytes: int = 5 << 20
    timeout_seconds: int = 45

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Limits:
        values = {}
        for key in MAXIMUM:
            raw = env.get("DOWNLOAD_" + key.upper())
            if raw is not None:
                try:
                    values[key] = int(raw)
                except ValueError:
                    values[key] = 0
        return cls(**values)

    def errors(self) -> list[str]:
        return [f"DOWNLOAD_{key.upper()} deve ficar entre 1 e {cap}"
                for key, cap in MAXIMUM.items() if not 1 <= getattr(self, key) <= cap]


MAXIMUM = dict(json_bytes=32 << 20, feed_bytes=128 << 20, expanded_bytes=256 << 20,
               image_bytes=16 << 20, timeout_seconds=300)
limits = ContextVar("limits", default=Limits())


class InvalidContent(ValueError):
    pass


class ContentTooLarge(InvalidContent):
    """Tamanho acima do orçamento de download ou expansão."""


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Prazo total de download excedido")
    return seconds


def bounded_read(stream, limit: int, deadline: float) -> bytes:
    headers = getattr(stream, "headers", None)
    declared = None
    if headers is not None:
        length = headers.get("Content-Length")
        if length is not None:
            if not length.isascii() or not length.isdigit() or len(length) > 18:
                raise InvalidContent("Content-Length inválido")
            declared = int(length)
            if declared > limit:
                raise ContentTooLarge("Resposta grande demais")
    data = bytearray()
    read = getattr(stream, "read1", None) or stream.read
    while True:
        remaining(deadline)
        chunk = read(min(65536, limit + 1 - len(data)))
        remaining(deadline)
        if not chunk:
            break
        if len(data) + len(chunk) > limit:
            raise ContentTooLarge("Resposta grande demais")
        data.extend(chunk)
    if declared is not None and declared != len(data):
        raise InvalidContent("Tamanho divergente")
    return bytes(data)


def feed_content(raw: bytes) -> bytes:
    policy = limits.get()
    if len(raw) > policy.feed_bytes:
        raise ContentTooLarge("Feed grande demais")
    if raw.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            raw = bounded_read(stream, policy.expanded_bytes, time.monotonic() + policy.timeout_seconds)
    if len(raw) > policy.expanded_bytes:
        raise ContentTooLarge("Feed grande demais")
    if not raw.strip():
        raise InvalidContent("Feed vazio")
    return raw
