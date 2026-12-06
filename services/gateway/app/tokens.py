"""Verifies access tokens with the auth service's public keys (JWKS)."""

import logging
import time
from typing import Any

import httpx
import jwt

log = logging.getLogger("gateway.tokens")

ALGORITHM = "RS256"
ISSUER = "badgerland-auth"
AUDIENCE = "badgerland"


class InvalidToken(Exception):
    pass


class TokenVerifier:
    """Caches the JWKS and refetches it when a token names a key it hasn't seen
    (after a key rotation), at most once every `refresh_interval` seconds."""

    def __init__(self, http: httpx.AsyncClient, jwks_url: str, refresh_interval: float = 30) -> None:
        self._http = http
        self._jwks_url = jwks_url
        self._refresh_interval = refresh_interval
        self._keys: dict[str, Any] = {}
        self._fetched_at = float("-inf")

    async def refresh(self) -> None:
        self._fetched_at = time.monotonic()
        try:
            res = await self._http.get(self._jwks_url, timeout=5)
            res.raise_for_status()
            self._keys = {k["kid"]: jwt.PyJWK(k, algorithm=ALGORITHM).key for k in res.json()["keys"]}
        except Exception as exc:
            log.warning("could not fetch JWKS from %s: %s", self._jwks_url, exc)

    async def _key(self, kid: str):
        if kid not in self._keys and time.monotonic() - self._fetched_at >= self._refresh_interval:
            await self.refresh()
        return self._keys.get(kid)

    async def verify(self, token: str) -> dict[str, Any]:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError:
            raise InvalidToken("Invalid token")
        key = await self._key(kid) if kid else None
        if key is None:
            raise InvalidToken("Unknown signing key")
        try:
            return jwt.decode(token, key, algorithms=[ALGORITHM], audience=AUDIENCE, issuer=ISSUER)
        except jwt.ExpiredSignatureError:
            raise InvalidToken("Token expired")
        except jwt.PyJWTError:
            raise InvalidToken("Invalid token")
