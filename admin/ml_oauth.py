"""Concessão privada do KW Admin. Não inicia coleta nem usa o KV do bot."""
import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from urllib.parse import urlencode

from cryptography.fernet import Fernet, InvalidToken

from mercadolivre_auth import EXPIRY_MARGIN, MlAuthError, post_form
from utils import HttpError
from .adaptive import file_lock, Stop
from .reports import check, read

AUTH = "https://auth.mercadolivre.com.br/authorization"
CALLBACK = "/oauth/mercadolivre/callback"
REDIRECT = "https://127.0.0.1:8443" + CALLBACK
KEYS = ("CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI", "TOKEN_KEY")
SCOPES = {"read", "write", "offline_access"}
_MUTEX = threading.Lock()


def valid(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[!-~]{1,4096}", value))


def token_record(data, now, previous):
    if not isinstance(data, dict) or "error" in data:
        raise MlAuthError("resposta_invalida")
    access, refresh, ttl = (data.get(k) for k in ("access_token", "refresh_token", "expires_in"))
    scopes = data.get("scope", " ".join(previous.get("scopes", [])))
    if (not valid(access) or type(ttl) is not int or not 0 < ttl <= 86400
            or str(data.get("token_type", "")).lower() != "bearer"
            or not isinstance(scopes, str)
            or (refresh is not None and not valid(refresh))):
        raise MlAuthError("resposta_invalida")
    known = sorted(SCOPES.intersection(scopes.split()))
    if (previous.get("refresh") or "offline_access" in known) and (
            not refresh or refresh == previous.get("refresh")):
        raise MlAuthError("rotacao_invalida")
    return dict(access=access, refresh=refresh, expires=now + ttl, scopes=known,
                success=now, status="valid")


class MercadoOAuth:
    def __init__(self, directory, env, *, clock=time.time, post=post_form):
        self.path = directory / "mercadolivre.enc"
        self.clock, self.post = clock, post
        self.pending = {}
        self.configuration = "absent"
        values = [env.get("ML_ADMIN_" + name, "") for name in KEYS]
        if not any(values):
            return
        self.configuration = "invalid"
        client, secret, redirect, key = values
        if not (all(map(valid, values)) and re.fullmatch(r"[1-9][0-9]{0,29}", client)
                and redirect == REDIRECT and re.fullmatch(r"[A-Za-z0-9_-]{43}=", key)):
            return
        try:
            self.cipher = Fernet(key.encode())
        except ValueError:
            return
        self.client, self.secret = client, secret
        self.configuration = "configured"

    @contextmanager
    def locked(self):
        if self.configuration != "configured":
            raise MlAuthError("configuracao")
        try:
            with _MUTEX, file_lock(self.path.with_suffix(".lock")):
                yield
        except Stop:
            raise MlAuthError("ocupado") from None
        except (OSError, ValueError, InvalidToken):
            raise MlAuthError("cofre_indisponivel") from None

    def load(self):
        if not self.path.exists() and not self.path.is_symlink():
            return {}
        data = json.loads(self.cipher.decrypt(read(self.path, 65536).encode()))
        if data["client"] != self.client:
            raise MlAuthError("aplicacao_divergente")
        return data

    def save(self, record):
        payload = self.cipher.encrypt(json.dumps(dict(record, client=self.client)).encode())
        check(self.path.parent)
        tmp = tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False)
        try:
            with tmp as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp.name, self.path)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def start(self, session):
        with self.locked():
            self.load()
            state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            # Uma operação pendente por painel. Reinício e novo início invalidam a anterior.
            self.pending = {state: (session, verifier, self.clock() + 300)}
            return AUTH + "?" + urlencode(dict(response_type="code", client_id=self.client,
                redirect_uri=REDIRECT, state=state, code_challenge=challenge, code_challenge_method="S256"))

    def complete(self, session, state, code):
        with self.locked():
            entry = self.pending.get(state)
            if not entry or entry[0] != session:
                raise MlAuthError("estado_invalido")
            del self.pending[state]
            if self.clock() >= entry[2] or not re.fullmatch(r"[A-Za-z0-9._~-]{1,1024}", code):
                raise MlAuthError("retorno_invalido")
            self.exchange(dict(grant_type="authorization_code", redirect_uri=REDIRECT,
                               code=code, code_verifier=entry[1]), {})

    def exchange(self, form, previous):
        now = int(self.clock())
        if previous:
            # Falha entre envio e gravação não pode causar replay após reiniciar.
            self.save(dict(status="reauthorize", error="rotacao_incerta", failed=now,
                           success=previous.get("success")))
        try:
            data = self.post(dict(form, client_id=self.client, client_secret=self.secret))
            result = token_record(data, now, previous)
        except HttpError as exc:
            reason = f"http_{exc.status}" if type(exc.status) is int and 400 <= exc.status <= 599 else "http"
        except TimeoutError:
            reason = "timeout"
        except MlAuthError:
            reason = "resposta_invalida"
        except Exception:
            reason = "transporte"
        else:
            self.save(result)
            return result["access"]
        if previous:
            self.save(dict(status="reauthorize", error=reason, failed=now, success=previous.get("success")))
        else:
            self.save(dict(self.load(), error=reason, failed=now))
        raise MlAuthError(reason)

    def token(self):
        """Uso futuro no backend. Só uma operação autorizada pode demandar renovação."""
        with self.locked():
            data = self.load()
            if data.get("status") != "valid":
                raise MlAuthError("autorizacao_necessaria")
            if data["expires"] > self.clock() + EXPIRY_MARGIN:
                return data["access"]
            if not data.get("refresh") or "offline_access" not in data["scopes"]:
                if data["expires"] > self.clock():
                    return data["access"]
                raise MlAuthError("expirado")
            return self.exchange(dict(grant_type="refresh_token", refresh_token=data["refresh"]), data)

    def revoke(self):
        with self.locked():
            self.pending.clear()
            self.load()
            self.save(dict(status="revoked"))

    def status(self):
        info = dict(configuration=self.configuration, authentication="pending", scopes=[],
                    discovery="disabled", api_health="unverified", last_query_success=None,
                    budget_used=None, budget_limit=None, last_oauth_success=None, last_error=None,
                    last_failure=None, capabilities="unverified")
        if self.configuration == "configured":
            with self.locked():
                data = self.load()
                state = data.get("status", "pending")
                if state == "valid" and self.clock() >= data["expires"]:
                    state = "expired"
                info.update(authentication=state, scopes=data.get("scopes", []),
                            last_oauth_success=data.get("success"), last_error=data.get("error"),
                            last_failure=data.get("failed"))
        return info
