"""Autenticação do Mercado Livre: renova o access_token com o refresh_token.

O ML troca o refresh_token a cada renovação. O token novo é salvo no banco (tabela kv),
senão a próxima renovação usaria um refresh_token já invalidado.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.parse
import urllib.request
from typing import Any, Callable

from utils import HttpError, oauth_tokens, open_url, redact

logger = logging.getLogger(__name__)
TOKEN_URL = "https://api.mercadolibre.com/oauth/token"
EXPIRY_MARGIN = 300  # renova 5 minutos antes de vencer
STATE_KEY = "ml_oauth_state"


class MlAuthError(RuntimeError):
    pass


def post_form(data: dict[str, str]) -> dict[str, Any]:
    request = urllib.request.Request(
        TOKEN_URL,
        data=urllib.parse.urlencode(data).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    # Tanto o código quanto o refresh podem ter sido consumidos antes de um timeout.
    try:
        body = open_url(request, timeout=15, max_bytes=32768, retries=1, retry_ambiguous=False)
        result = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        raise MlAuthError("Resposta OAuth inválida") from None
    if not isinstance(result, dict) or "error" in result:
        raise MlAuthError("Resposta OAuth inválida")
    return result


class MercadoLivreAuth:
    """Dois modos:
    - OAuth (client_id + client_secret + refresh_token): renova sozinho.
    - Estático (só access_token): usa o token até ele expirar; sem renovação.
    """

    def __init__(
        self,
        *,
        client_id: str = "",
        client_secret: str = "",
        refresh_token: str = "",
        access_token: str = "",
        store: Any = None,
        post: Callable[[dict[str, str]], dict[str, Any]] = post_form,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.store = store
        self._post = post
        self._clock = clock
        self._secrets = [client_secret, refresh_token, access_token]
        self._state = self._load(refresh_token, access_token)
        self._protect_tokens()

    def _protect_tokens(self) -> None:
        current = (self._state["access_token"], self._state["refresh_token"])
        oauth_tokens.set(current + oauth_tokens.get()[:2])

    @property
    def oauth(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _load(self, seed_refresh: str, seed_access: str) -> dict[str, Any]:
        state: dict[str, Any] = {"access_token": seed_access, "expires_at": 0.0, "refresh_token": seed_refresh}
        if self.store is not None:
            saved = self.store.get_kv(STATE_KEY)
            if saved:
                loaded = json.loads(saved)
                # O refresh_token salvo é o mais novo: tem prioridade sobre o do .env.
                if loaded.get("refresh_token"):
                    state["refresh_token"] = loaded["refresh_token"]
                state["access_token"] = loaded.get("access_token", "")
                state["expires_at"] = float(loaded.get("expires_at", 0.0))
        return state

    def _save(self) -> None:
        if self.store is not None:
            self.store.set_kv(STATE_KEY, json.dumps(self._state))

    def token(self) -> str | None:
        if not self.oauth:
            return self._state["access_token"] or None
        if self._state["access_token"] and self._clock() < self._state["expires_at"] - EXPIRY_MARGIN:
            return self._state["access_token"]
        return self._refresh()

    def header(self) -> dict[str, str] | None:
        token = self.token()
        return {"Authorization": f"Bearer {token}"} if token else None

    def invalidate(self) -> None:
        """Chamado quando a API responde 401: força uma renovação na próxima chamada."""
        if self.oauth:
            self._state["access_token"] = ""
            self._state["expires_at"] = 0.0
            self._save()

    def _refresh(self) -> str:
        if not self._state["refresh_token"]:
            raise MlAuthError("Mercado Livre: sem refresh_token. Gere um novo (veja o README).")
        try:
            data = self._post({
                "grant_type": "refresh_token",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self._state["refresh_token"],
            })
        except HttpError as exc:
            if exc.status in (400, 401):
                raise MlAuthError(
                    "Mercado Livre recusou a renovação (credenciais ou refresh_token inválidos ou revogados). "
                    "Gere um novo refresh_token pelo painel de aplicativos."
                ) from None
            raise MlAuthError(redact(f"renovação do token falhou: HTTP {exc.status}", self._secrets)) from None
        except OSError as exc:
            raise MlAuthError(redact(f"renovação do token falhou: {type(exc).__name__}", self._secrets)) from None

        access = data.get("access_token")
        if not access:
            raise MlAuthError("Mercado Livre não devolveu access_token na renovação")
        self._state["access_token"] = access
        self._state["expires_at"] = self._clock() + float(data.get("expires_in", 21600))
        # Se vier refresh_token novo, ele substitui o antigo (o antigo já não vale).
        self._state["refresh_token"] = data.get("refresh_token") or self._state["refresh_token"]
        self._protect_tokens()
        self._save()
        logger.info("Mercado Livre: token renovado")
        return access
