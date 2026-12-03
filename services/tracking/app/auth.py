"""Logins are CRM accounts: every request needs a token issued by the CRM.

Tokens are checked with the CRM's /auth/me and the answer is cached in Redis
for a short time, so a revoked token stops working within AUTH_CACHE_SECONDS.
"""

import hashlib
import json
import logging
import os
from dataclasses import dataclass

import redis
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import cache, crm_client

log = logging.getLogger(__name__)

AUTH_CACHE_SECONDS = int(os.environ.get("AUTH_CACHE_SECONDS", "60"))

bearer = HTTPBearer(auto_error=False, description="Token from the CRM's /auth/login")


@dataclass
class CurrentUser:
    id: int
    email: str
    full_name: str
    token: str  # forwarded on calls to the CRM


def _cache_key(token: str) -> str:
    return "auth:" + hashlib.sha256(token.encode()).hexdigest()


def _cached(token: str) -> dict | None:
    try:
        raw = cache.client.get(_cache_key(token))
    except redis.RedisError:
        log.warning("Auth cache unavailable", exc_info=True)
        return None
    return json.loads(raw) if raw else None


def _remember(token: str, user: dict) -> None:
    try:
        cache.client.set(_cache_key(token), json.dumps(user), ex=AUTH_CACHE_SECONDS)
    except redis.RedisError:
        log.warning("Auth cache unavailable", exc_info=True)


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> CurrentUser:
    if creds is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Log in with the CRM's /auth/login and send the token as a Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = creds.credentials
    user = _cached(token)
    if user is None:
        try:
            me = crm_client.current_user(token)
        except crm_client.CRMAuthError as exc:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Invalid or expired token",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        except crm_client.CRMUnavailableError as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, f"Can't check login: {exc}"
            ) from exc
        user = {k: me[k] for k in ("id", "email", "full_name")}
        _remember(token, user)
    return CurrentUser(token=token, **user)
