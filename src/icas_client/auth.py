"""OAuth2 client-credentials token cache. No refresh token — remint on expiry."""

from __future__ import annotations

import base64
import time
from typing import Any

import httpx

from icas_client.errors import AuthError


class TokenCache:
    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: str,
        *,
        skew_seconds: int = 60,
    ):
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.skew_seconds = skew_seconds
        self._token: str | None = None
        self._expires_at: float = 0.0

    def _basic(self) -> str:
        raw = f"{self.client_id}:{self.client_secret}".encode()
        return base64.b64encode(raw).decode()

    def get(self, client: httpx.Client | None = None) -> str:
        now = time.time()
        if self._token and now < self._expires_at - self.skew_seconds:
            return self._token
        own = client is None
        http = client or httpx.Client(timeout=30.0)
        try:
            response = http.post(
                self.token_url,
                headers={
                    "Authorization": f"Basic {self._basic()}",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                data={"grant_type": "client_credentials"},
            )
        finally:
            if own:
                http.close()
        if response.status_code >= 400:
            try:
                payload: Any = response.json()
            except Exception:
                payload = {"detail": response.text}
            raise AuthError(response.status_code, payload if isinstance(payload, dict) else {"detail": payload})
        data = response.json()
        self._token = data["access_token"]
        self._expires_at = now + int(data.get("expires_in", 3600))
        return self._token

    def invalidate(self) -> None:
        self._token = None
        self._expires_at = 0.0
