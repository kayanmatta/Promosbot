"""Canais de envio. Cada canal devolve SendResult; nunca lança exceção para o ciclo."""
from __future__ import annotations

import http.client
import json
import logging
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from image_download import download
from formatter import TELEGRAM_CAPTION_MAX, TELEGRAM_TEXT_MAX, telegram_size
from limits import limits
from utils import HttpError, open_url, redact, retry_after

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class SendResult:
    ok: bool
    error: str = ""
    dry_run: bool = False
    uncertain: bool = False
    permanent: bool = False
    retry_after: float = 0
    status: int | None = None
    message_id: str | None = None


def _message_id(value) -> str | None:
    if type(value) not in (str, int):
        return None
    text = str(value)
    return text if text.strip() and text.isprintable() and len(text) <= 256 else None


def _response(body: bytes) -> dict:
    try:
        value = json.loads(body)
    except (ValueError, UnicodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _http_failure(status: int, error: str, wait: float) -> SendResult:
    uncertain = not 400 <= status < 500 or status == 408
    return SendResult(False, error, uncertain=uncertain, permanent=not uncertain and status != 429,
                      retry_after=wait, status=status)


class Channel(Protocol):
    name: str
    kind: str  # "html" ou "plain": define qual formatador usar

    def send(self, text: str, image_url: str | None = None) -> SendResult: ...


# ---------------------------------------------------------------- Telegram

def telegram_form(url: str, fields: dict) -> urllib.request.Request:
    # O transporte usa http.client direto, sem o handler de formulários de urllib.
    return urllib.request.Request(
        url, data=urllib.parse.urlencode(fields).encode(), method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )


class TelegramChannel:
    name = "telegram"
    kind = "html"

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        dry_run: bool = False,
        secrets: list[str] | None = None,
    ) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.dry_run = dry_run
        self.secrets = [bot_token, *(secrets or [])]

    def send(self, text: str, image_url: str | None = None) -> SendResult:
        if self.dry_run:
            print(f"[DRY-RUN Telegram]\n{redact(text, self.secrets)}\n")
            return SendResult(ok=True, dry_run=True)
        size = telegram_size(text)
        if size > TELEGRAM_TEXT_MAX:
            return SendResult(False, "message_size", permanent=True)
        if image_url and size <= TELEGRAM_CAPTION_MAX:
            try:
                image = download(image_url, limits.get().image_bytes, limits.get().timeout_seconds)
            except (ValueError, OSError, HttpError, http.client.HTTPException):
                logger.warning("Imagem indisponível antes da publicação")
            else:
                result = self._call("sendPhoto", {"chat_id": self.chat_id, "caption": text,
                                                 "parse_mode": "HTML"}, image=image)
                if result.status != 400 or result.uncertain or result.retry_after:
                    return result
                logger.warning("Foto rejeitada pelo Telegram, enviando texto")
        return self._call(
            "sendMessage",
            {
                "chat_id": self.chat_id,
                "text": text,
                "parse_mode": "HTML",
                "link_preview_options": json.dumps({"is_disabled": True}),
            },
        )

    def send_alert(self, message: str) -> SendResult:
        return self._call("sendMessage", {"chat_id": self.chat_id, "text": message[:TELEGRAM_TEXT_MAX]})

    def _call(self, method: str, data: dict[str, str], *, image: bytes | None = None) -> SendResult:
        url = f"https://api.telegram.org/bot{self.bot_token}/{method}"
        if image is None:
            request = telegram_form(url, data)
        else:
            boundary = secrets.token_hex(24)
            parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                     for k, v in data.items()]
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; '
                         'filename="photo"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode())
            parts.extend((image, f"\r\n--{boundary}--\r\n".encode()))
            request = urllib.request.Request(url, data=b"".join(parts), method="POST",
                                             headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            body = open_url(request, timeout=30, retries=1, retry_ambiguous=False)
        except HttpError as exc:
            error = f"HTTP {exc.status}"
            return _http_failure(exc.status, error, exc.retry_after)
        except OSError as exc:
            return SendResult(False, type(exc).__name__, uncertain=True)
        payload = _response(body)
        if payload.get("ok") is True:
            data = payload.get("result")
            identifier = data.get("message_id") if isinstance(data, dict) else None
            return SendResult(True, message_id=_message_id(identifier))
        error = "Telegram sem sucesso confirmado"
        if payload.get("ok") is False and isinstance(payload.get("error_code"), int):
            return _http_failure(payload["error_code"], error, retry_after(None, body.decode("utf-8")))
        return SendResult(False, error, uncertain=payload.get("ok") is not False)


# ---------------------------------------------------------------- WhatsApp via Evolution API

class WhatsAppChannel:
    """Evolution API (não oficial, via Baileys). Um canal por destino para falhar isoladamente."""

    kind = "plain"

    def __init__(self, api_url: str, api_key: str, instance: str, target: str, *, dry_run: bool = False) -> None:
        self.api_url = api_url.rstrip("/")
        self.api_key = api_key
        self.instance = instance
        self.target = target
        self.dry_run = dry_run
        self.name = f"whatsapp:{target}"
        self.secrets = [api_key]

    def send(self, text: str, image_url: str | None = None) -> SendResult:
        if self.dry_run:
            print(f"[DRY-RUN WhatsApp]\n{redact(text, self.secrets)}\n")
            return SendResult(ok=True, dry_run=True)
        url = f"{self.api_url}/message/sendText/{urllib.parse.quote(self.instance, safe='')}"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["apikey"] = self.api_key
        request = urllib.request.Request(
            url,
            data=json.dumps({"number": self.target, "text": text}).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            body = open_url(request, timeout=30, retries=1, retry_ambiguous=False, evolution=self.api_url)
        except HttpError as exc:
            error = f"HTTP {exc.status}"
            return _http_failure(exc.status, error, exc.retry_after)
        except OSError as exc:
            return SendResult(False, type(exc).__name__, uncertain=True)
        payload = _response(body)
        key = payload.get("key")
        identifier = _message_id(key.get("id")) if isinstance(key, dict) else None
        if (identifier and not payload.get("error") and payload.get("success") is not False
                and payload.get("status") in ("SERVER_ACK", "DELIVERY_ACK", "READ", "PLAYED")):
            return SendResult(True, message_id=identifier)
        return SendResult(False, "Sem confirmação da Evolution", uncertain=True, message_id=identifier)


# ---------------------------------------------------------------- WhatsApp via Baileys (worker persistente)

def worker_environment() -> dict[str, str]:
    keys = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "TZ")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    env["PROMO_PYTHON"] = sys.executable
    return env


class BaileysWorker:
    """Mantém UMA conexão Baileys aberta (whatsapp-test/worker.mjs) e envia pedidos por JSON linha a linha.

    Antes, cada mensagem abria uma conexão nova. Isso aumenta o risco de o WhatsApp
    desconfiar do número. Aqui a conexão é reaproveitada e reiniciada só quando cai.
    """

    def __init__(
        self,
        workdir: Path | None = None,
        *,
        command: list[str] | None = None,
        ready_timeout: float = 120.0,
        request_timeout: float = 120.0,
        secrets: list[str] | None = None,
    ) -> None:
        self.workdir = Path(workdir or ROOT / "whatsapp-test")
        self.command = command or ["node", "worker.mjs"]
        self.ready_timeout = ready_timeout
        self.request_timeout = request_timeout
        self.secrets = list(secrets or [])
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue | None = None
        self._next_id = 0
        self._lock = threading.Lock()

    # -- processo ------------------------------------------------------
    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _reader(self, proc: subprocess.Popen, lines: queue.Queue) -> None:
        for line in proc.stdout:  # type: ignore[union-attr]
            lines.put(line.strip())
        lines.put(None)  # sentinela: o processo fechou a saída

    def _stderr_reader(self, proc: subprocess.Popen) -> None:
        for line in proc.stderr:  # type: ignore[union-attr]
            if line.strip():
                logger.debug("Baileys escreveu em stderr")

    def _start(self) -> None:
        self.close()
        proc = subprocess.Popen(
            self.command,
            cwd=self.workdir,
            env=worker_environment(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        lines: queue.Queue = queue.Queue()
        self._threads = [
            threading.Thread(target=self._reader, args=(proc, lines), daemon=True),
            threading.Thread(target=self._stderr_reader, args=(proc,), daemon=True),
        ]
        for thread in self._threads:
            thread.start()
        self._proc, self._lines = proc, lines
        deadline = time.monotonic() + self.ready_timeout
        while True:
            message = self._next_message(deadline)
            if message.get("event") == "ready":
                logger.info("WhatsApp (Baileys) conectado")
                return
            if message.get("event") == "error":
                raise RuntimeError(message.get("error", "erro ao iniciar o WhatsApp"))

    def _next_message(self, deadline: float) -> dict:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or self._lines is None:
            raise TimeoutError("WhatsApp não conectou a tempo")
        try:
            line = self._lines.get(timeout=remaining)
        except queue.Empty as exc:
            raise TimeoutError("WhatsApp não respondeu a tempo") from exc
        if line is None:
            raise RuntimeError("worker do WhatsApp encerrou")
        if not line:
            return {}
        try:
            message = json.loads(line)
            return message if isinstance(message, dict) else {}
        except ValueError:  # saída que não é JSON (ex.: log do Baileys): ignora
            logger.debug("Baileys retornou saída não JSON")
            return {}

    # -- API -----------------------------------------------------------
    def request(self, payload: dict) -> dict:
        """Envia um pedido e devolve a resposta. A fila controla novas tentativas."""
        with self._lock:
            dispatched = False
            try:
                if not self._alive():
                    self._start()
                self._next_id += 1
                request_id = self._next_id
                assert self._proc and self._proc.stdin
                dispatched = True
                self._proc.stdin.write(json.dumps({**payload, "id": request_id}) + "\n")
                self._proc.stdin.flush()
                deadline = time.monotonic() + self.request_timeout
                while True:
                    message = self._next_message(deadline)
                    if not message.get("event") and message.get("id") == request_id:
                        return message
            except (OSError, RuntimeError, TimeoutError, ValueError, AssertionError) as exc:
                self.close()
                return {"ok": False, "error": redact(str(exc), self.secrets), "uncertain": dispatched}

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        self._lines = None
        if proc is None:
            return
        try:
            if proc.stdin and proc.poll() is None:
                proc.stdin.write(json.dumps({"cmd": "exit", "id": 0}) + "\n")
                proc.stdin.flush()
            proc.wait(timeout=5)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait()
        for thread in getattr(self, "_threads", []):
            thread.join(timeout=2)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream:
                try:
                    stream.close()
                except OSError:
                    pass
        self._threads = []


class BaileysWhatsAppChannel:
    kind = "plain"

    def __init__(
        self,
        target: str,
        *,
        dry_run: bool = False,
        worker: BaileysWorker | None = None,
        secrets: list[str] | None = None,
    ) -> None:
        self.target = target
        self.dry_run = dry_run
        self.worker = worker
        self.name = f"whatsapp:{target}"
        self.secrets = list(secrets or [])

    def send(self, text: str, image_url: str | None = None) -> SendResult:
        if self.dry_run:
            extra = "\n[imagem]" if image_url else ""
            print(f"[DRY-RUN WhatsApp]\n{redact(text, self.secrets)}{extra}\n")
            return SendResult(ok=True, dry_run=True)
        if self.worker is None:
            return SendResult(False, "worker do WhatsApp não configurado")
        response = self.worker.request(
            {"cmd": "send", "to": self.target, "text": text, "imageUrl": image_url or "",
             "imageLimit": limits.get().image_bytes, "imageSeconds": min(45, limits.get().timeout_seconds)}
        )
        identifier = _message_id(response.get("message_id"))
        if response.get("ok") is True and not response.get("uncertain"):
            return SendResult(True, message_id=identifier)
        error = redact(str(response.get("error", "erro desconhecido")), self.secrets)
        return SendResult(False, error, permanent=bool(response.get("permanent")),
                          uncertain=response.get("ok") is not False or bool(response.get("uncertain")),
                          message_id=identifier)
