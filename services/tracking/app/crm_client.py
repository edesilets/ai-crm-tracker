"""Talks to the CRM service over HTTP, passing along the caller's login token."""

import os

import httpx

CRM_URL = os.environ.get("CRM_URL", "http://crm:8000").rstrip("/")
TIMEOUT = 5


class CRMUnavailableError(Exception):
    pass


class CRMAuthError(Exception):
    """The CRM rejected the token."""


def _get(path: str, token: str) -> httpx.Response:
    try:
        resp = httpx.get(
            f"{CRM_URL}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise CRMUnavailableError(f"Could not reach CRM: {exc}") from exc
    if resp.status_code == 401:
        raise CRMAuthError("Token rejected by CRM")
    return resp


def current_user(token: str) -> dict:
    """The CRM user a token belongs to."""
    resp = _get("/auth/me", token)
    if resp.status_code != 200:
        raise CRMUnavailableError(f"CRM returned HTTP {resp.status_code}")
    return resp.json()


def get_job_site(job_id: int, token: str) -> dict | None:
    """A CRM job's status, customer and site address; None if there's no such job."""
    resp = _get(f"/jobs/{job_id}/site", token)
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise CRMUnavailableError(f"CRM returned HTTP {resp.status_code}")
    return resp.json()
