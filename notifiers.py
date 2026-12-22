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
SESSION_LEASE_PATH = ROOT / "whatsapp-test" / "session.lease"


class _SessionLease:
    """Cross-process lease for the single paired WhatsApp session."""

    def __init__(self, timeout: float):
        self.timeout = timeout
        self.file = None

    def acquire(self) -> None:
        self.file = SESSION_LEASE_PATH.open("a+b")
        if os.name == "nt":
            import msvcrt
            if SESSION_LEASE_PATH.stat().st_size == 0:
                self.file.write(b"0")
                self.file.flush()
            operation = msvcrt.LK_NBLCK
        else:
            import fcntl
            operation = fcntl.LOCK_EX | fcntl.LOCK_NB

        deadline = time.monotonic() + self.timeout
        while True:
            try:
                self.file.seek(0)
                if os.name == "nt":
                    msvcrt.locking(self.file.fileno(), operation, 1)
                else:
                    fcntl.flock(self.file.fileno(), operation)
                return
            except (OSError, BlockingIOError):
                if time.monotonic() >= deadline:
                    self.release()
                    raise TimeoutError("WhatsApp está ocupado por outra operação")
                time.sleep(0.1)

    def release(self) -> None:
        if self.file is None:
            return
        try:
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        self.file.close()
        self.file = None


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


class BaileysWorkerLocal:
    """Worker LOCAL (dono da sessao): mantem UMA conexao Baileys aberta
    (whatsapp-test/worker.mjs) e envia pedidos por JSON linha a linha.

    Quem deve criar este e so o servico unico do admin
    (kw_whatsapp_service) ou, sem servico, um processo sozinho com o
    lease. Todo o resto usa BaileysWorker(), que vira cliente do
    servico quando ele esta de pe — postagem e captura na mesma
    sessao, sem um processo substituir a conexao do outro.
    """

    def __init__(
        self,
        workdir: Path | None = None,
        *,
        command: list[str] | None = None,
        allowed_targets: list[str] | None = None,
        ready_timeout: float = 120.0,
        request_timeout: float = 120.0,
        lease_timeout: float = 15.0,
        secrets: list[str] | None = None,
        allowed_coupon_groups: list[str] | None = None,
        diag_log=None,
    ) -> None:
        self.workdir = Path(workdir or ROOT / "whatsapp-test")
        self.command = command or ["node", "worker.mjs"]
        self.allowed_targets = tuple(allowed_targets or ())
        self.ready_timeout = ready_timeout
        self.request_timeout = request_timeout
        self.lease_timeout = lease_timeout
        self.secrets = list(secrets or [])
        self.allowed_coupon_groups = tuple(allowed_coupon_groups or ())
        self._session_lease: _SessionLease | None = None
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue | None = None
        self._next_id = 0
        self._lock = threading.Lock()
        self._diag_log = diag_log

    # -- processo ------------------------------------------------------
    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _reader(self, proc: subprocess.Popen, lines: queue.Queue) -> None:
        for line in proc.stdout:  # type: ignore[union-attr]
            lines.put(line.strip())
        lines.put(None)  # sentinela: o processo fechou a saída

    def _stderr_reader(self, proc: subprocess.Popen) -> None:
        for line in proc.stderr:  # type: ignore[union-attr]
            texto = line.strip()
            if texto:
                # Diag do worker ([worker] ...) era descartado: sem
                # ele, morte do node virava "encerrou" sem causa.
                if self._diag_log is not None:
                    try:
                        self._diag_log(f"WhatsApp worker: {texto[:200]}")
                    except Exception:
                        pass
                else:
                    logger.info("Baileys stderr: %s", texto[:200])

    def _start(self) -> None:
        self.close()
        lease = _SessionLease(self.lease_timeout)
        lease.acquire()
        self._session_lease = lease
        proc = subprocess.Popen(
            self.command,
            cwd=self.workdir,
            env={**worker_environment(),
                 "PROMO_ALLOWED_TARGETS": json.dumps(self.allowed_targets),
                 "PROMO_COUPON_ALLOWED_GROUPS": json.dumps(self.allowed_coupon_groups)},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            # Sem console do node na frente do operador (jogo/trabalho).
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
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
                # worker.mjs emite category (session_missing,
                # session_logged_out, session_replaced...): preservar
                # para o servico/captador distinguirem a causa.
                raise RuntimeError(message.get("category")
                                   or message.get("error")
                                   or "erro ao iniciar o WhatsApp")

    def _next_message(self, deadline: float) -> dict:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or self._lines is None:
            raise TimeoutError("WhatsApp não conectou a tempo")
        try:
            line = self._lines.get(timeout=remaining)
        except queue.Empty as exc:
            raise TimeoutError("WhatsApp não respondeu a tempo") from exc
        if line is None:
            raise RuntimeError(
                "worker do WhatsApp encerrou "
                f"(codigo {self._proc.poll() if self._proc else '?'})")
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
            if self._session_lease is not None:
                self._session_lease.release()
                self._session_lease = None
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
        if self._session_lease is not None:
            self._session_lease.release()
            self._session_lease = None


def BaileysWorker(workdir: Path | None = None, **kwargs):
    """Compativel com o uso antigo, mas cliente do servico unico.

    Com o admin aberto, devolve WhatsAppServiceClient (request/close/
    _alive iguais; close nao mata o worker do dono). Sem servico
    (admin fechado, CLI manual, service.json velho) ou com
    KW_WA_OWNER=1/comando customizado, devolve o worker local com
    lease, o comportamento antigo. Se o servico cair antes do
    despacho, o cliente cai para o local sozinho.
    """
    if os.environ.get("KW_WA_OWNER") != "1" and not kwargs.get("command"):
        try:
            from kw_whatsapp_service import cliente_se_disponivel
            service_file = (Path(workdir) / "service.json"
                            if workdir else None)
            cliente = cliente_se_disponivel(
                service_file=service_file,
                allowed_targets=kwargs.get("allowed_targets"),
                allowed_coupon_groups=kwargs.get("allowed_coupon_groups"),
                request_timeout=kwargs.get("request_timeout", 120.0),
                secrets=kwargs.get("secrets"),
                local_factory=lambda: BaileysWorkerLocal(workdir, **kwargs),
            )
            if cliente is not None:
                return cliente
        except Exception:
            logger.debug("Servico unico do WhatsApp indisponivel; "
                         "usando worker local")
    return BaileysWorkerLocal(workdir, **kwargs)


class BaileysWhatsAppChannel:
    kind = "plain"

    def __init__(
        self,
        target: str,
        *,
        dry_run: bool = False,
        worker=None,  # BaileysWorkerLocal ou cliente do servico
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
        pedido = {"cmd": "send", "to": self.target, "text": text,
                  "imageUrl": image_url or "",
                  "imageLimit": limits.get().image_bytes,
                  "imageSeconds": min(45, limits.get().timeout_seconds)}
        response = self.worker.request(pedido)
        # "Ocupado" (lease de outro processo, ex.: captador com worker
        # local) nao e recusa final: nada foi despachado, entao espera
        # e tenta de novo com teto. Incerto NUNCA repete (duplicaria).
        for espera in (5, 15, 30):
            erro = str(response.get("error") or "").lower()
            if (response.get("ok") is True or response.get("uncertain")
                    or response.get("permanent")
                    or ("ocupado" not in erro and "lease" not in erro)):
                break
            logger.info("WhatsApp ocupado; postagem aguarda %ss e "
                        "tenta de novo", espera)
            time.sleep(espera)
            # Servico unico pode ter subido nesse meio-tempo: prefere
            # ele ao worker local que disputava o lease.
            try:
                from kw_whatsapp_service import cliente_se_disponivel
                cliente = cliente_se_disponivel(
                    allowed_targets=[self.target], secrets=self.secrets)
            except Exception:
                cliente = None
            if cliente is not None:
                self.worker = cliente
            response = self.worker.request(pedido)
        identifier = _message_id(response.get("message_id"))
        if identifier and response.get("ok") is True and not response.get("uncertain"):
            return SendResult(True, message_id=identifier)
        error = redact(str(response.get("error", "erro desconhecido")), self.secrets)
        return SendResult(False, error, permanent=bool(response.get("permanent")),
                          uncertain=response.get("ok") is not False or bool(response.get("uncertain")),
                          message_id=identifier)
