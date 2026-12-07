"""Async client for Shockfront's centralized agent memory.

It speaks ``/memory/v1`` (contract M3) and nothing else. Identity (subject/session) is computed
by the caller with :func:`subject_wire` / :func:`session_wire`. It never logs content, and error
messages carry the edge's ``message`` (which never contains content) and never the API key.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from astromesh.errors import (
    SharedMemoryAuthError,
    SharedMemoryError,
    SharedMemoryInvalidContentError,
    SharedMemoryNotFoundError,
    SharedMemoryNotGrantedError,
    SharedMemoryQuotaError,
    SharedMemoryRejectedError,
    SharedMemoryUnavailableError,
    SharedMemoryUnknownTypeError,
)
from astromesh.memory.shared.config import DEFAULT_MEMORY_ENDPOINT
from astromesh.providers.shockfront import DEFAULT_KEY_ENV

_WIRE_RE = re.compile(r"[A-Za-z0-9:._-]{1,128}")

_CODE_CLASSES: dict[str, type[SharedMemoryError]] = {
    "memory.unknown_type": SharedMemoryUnknownTypeError,
    "memory.not_granted": SharedMemoryNotGrantedError,
    "memory.invalid_content": SharedMemoryInvalidContentError,
    "memory.rejected": SharedMemoryRejectedError,
    "memory.quota_exceeded": SharedMemoryQuotaError,
    "memory.not_found": SharedMemoryNotFoundError,
    "memory.unavailable": SharedMemoryUnavailableError,
}


@dataclass(frozen=True)
class MemoryTypeInfo:
    name: str
    format: str
    scope: str
    approval: str
    mode: str
    read: bool
    write: bool
    delete: bool
    max_chars: int | None = None
    schema: dict | None = None


@dataclass(frozen=True)
class WriteResult:
    id: str
    version: int
    status: str
    findings: tuple[str, ...]


@dataclass(frozen=True)
class SharedItem:
    id: str
    type: str
    version: int
    status: str
    content: Any
    score: float | None
    created_at: str


@dataclass(frozen=True)
class SearchResult:
    items: tuple[SharedItem, ...]
    trace_id: str


def subject_wire(raw: str, *, agent_name: str, hmac_key: str | None) -> str:
    """Pseudonymous subject id: ``h1:<HMAC-SHA256>`` with a key, else ``s1:<SHA-256>``."""
    if hmac_key:
        digest = hmac.new(hmac_key.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256)
        return "h1:" + digest.hexdigest()
    data = agent_name.encode("utf-8") + b"\x00" + raw.encode("utf-8")
    return "s1:" + hashlib.sha256(data).hexdigest()


def session_wire(raw: str | None) -> str | None:
    """Session id as the edge accepts it; out-of-charset or too long ids are hashed (``x1:``)."""
    if not raw:
        return None
    if _WIRE_RE.fullmatch(raw):
        return raw
    return "x1:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _bad_response(what: str, cause: BaseException | None = None) -> SharedMemoryUnavailableError:
    return SharedMemoryUnavailableError(
        f"Shockfront memory returned an unexpected {what}",
        code="memory.bad_response",
        cause=cause,
    )


def _raise_for_error(resp: httpx.Response) -> None:
    status = resp.status_code
    code: str | None = None
    message = ""
    rule: str | None = None
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            c, m, r = err.get("code"), err.get("message"), err.get("rule")
            code = c if isinstance(c, str) else None
            message = m if isinstance(m, str) else ""
            rule = r if isinstance(r, str) else None
        parsed = True
    except ValueError:
        parsed = False
    text = message or f"Shockfront memory answered HTTP {status}"

    if code in _CODE_CLASSES:
        cls = _CODE_CLASSES[code]
        if cls is SharedMemoryRejectedError:
            raise SharedMemoryRejectedError(text, rule=rule, code=code, status=status)
        raise cls(text, code=code, status=status)
    if status == 401 or code == "edge.unauthorized":
        raise SharedMemoryAuthError(text, code=code or "edge.unauthorized", status=status)
    if status == 429:
        raise SharedMemoryQuotaError(text, code=code or "memory.quota_exceeded", status=status)
    if status >= 500 or not parsed:
        raise SharedMemoryUnavailableError(text, reason=code or "memory.unavailable", status=status)
    raise SharedMemoryError(text, code=code or f"memory.http_{status}", status=status)


class ShockfrontMemoryClient:
    def __init__(
        self,
        *,
        endpoint: str = DEFAULT_MEMORY_ENDPOINT,
        api_key_env: str = DEFAULT_KEY_ENV,
        timeout: float = 10.0,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self._api_key_env = api_key_env
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    def _key(self) -> str:
        key = os.environ.get(self._api_key_env, "").strip()
        if not key:
            raise SharedMemoryAuthError(
                f"Shockfront memory API key is missing: set the {self._api_key_env} "
                "environment variable",
                code="memory.missing_api_key",
                status=None,
            )
        return key

    async def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        key = self._key()
        try:
            resp = await self._get_client().request(
                method,
                f"{self.endpoint}{path}",
                json=body,
                headers={"X-Shockfront-Key": key},
            )
        except httpx.TimeoutException as exc:
            raise SharedMemoryUnavailableError(
                "Shockfront memory timed out", code="memory.timeout", cause=exc
            ) from exc
        except httpx.TransportError as exc:
            raise SharedMemoryUnavailableError(
                f"Shockfront memory is unreachable ({type(exc).__name__})",
                code="memory.transport",
                cause=exc,
            ) from exc
        if resp.status_code >= 400:
            _raise_for_error(resp)
        try:
            return resp.json()
        except ValueError as exc:
            raise _bad_response("body", exc) from exc

    async def list_types(self) -> list[MemoryTypeInfo]:
        data = await self._request("GET", "/types")
        try:
            return [
                MemoryTypeInfo(
                    name=t["name"],
                    format=t["format"],
                    scope=t["scope"],
                    approval=t["approval"],
                    mode=t["mode"],
                    read=bool(t["read"]),
                    write=bool(t["write"]),
                    delete=bool(t["delete"]),
                    max_chars=t.get("max_chars"),
                    schema=t.get("schema"),
                )
                for t in data["types"]
            ]
        except (KeyError, TypeError, AttributeError) as exc:
            raise _bad_response("types listing", exc) from exc

    async def write(
        self,
        *,
        type: str,
        content: Any,
        key: str | None = None,
        session: str | None = None,
        subject: str | None = None,
    ) -> WriteResult:
        body = {
            "type": type,
            "content": content,
            "key": key,
            "session": session,
            "subject": subject,
        }
        data = await self._request(
            "POST", "/write", {k: v for k, v in body.items() if v is not None}
        )
        try:
            return WriteResult(
                id=data["id"],
                version=data["version"],
                status=data["status"],
                findings=tuple(data.get("findings") or ()),
            )
        except (KeyError, TypeError, AttributeError) as exc:
            raise _bad_response("write result", exc) from exc

    async def search(
        self,
        *,
        query: str,
        types: Sequence[str],
        session: str | None = None,
        subject: str | None = None,
        top_k: int | None = None,
    ) -> SearchResult:
        body = {
            "query": query,
            "types": list(types),
            "session": session,
            "subject": subject,
            "top_k": top_k,
        }
        data = await self._request(
            "POST", "/search", {k: v for k, v in body.items() if v is not None}
        )
        try:
            items = tuple(
                SharedItem(
                    id=i["id"],
                    type=i["type"],
                    version=i["version"],
                    status=i["status"],
                    content=i["content"],
                    score=i.get("score"),
                    created_at=i["created_at"],
                )
                for i in data["items"]
            )
            return SearchResult(items=items, trace_id=data["trace_id"])
        except (KeyError, TypeError, AttributeError) as exc:
            raise _bad_response("search result", exc) from exc
