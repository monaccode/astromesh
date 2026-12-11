"""Read path of an agent's shared memory (Shockfront ``/memory/v1``).

``SharedMemory`` turns the agent's ``memory.shared`` config into searches against the edge and
returns the items grouped by memory level. It never logs content or keys: only agent names,
type names and error codes.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable, Mapping
from typing import Any

from astromesh.errors import (
    SharedMemoryAuthError,
    SharedMemoryError,
    SharedMemoryUnavailableError,
)
from astromesh.memory.shared.config import SharedMemoryConfig, SharedReadEntry
from astromesh.memory.shared.shockfront import (
    GROUPS,
    MemoryTypeInfo,
    SearchResult,
    ShockfrontMemoryClient,
    session_wire,
    subject_wire,
)

logger = logging.getLogger(__name__)

MAX_QUERY_CHARS = 4000
UNAVAILABLE_COOLDOWN_S = 30.0
TYPES_TTL_S = 300.0
TYPES_RETRY_S = 30.0

_UNREADABLE_CODES = ("memory.not_granted", "memory.unknown_type")


def empty_shared() -> dict[str, list[dict]]:
    """A fresh result with the five level keys, all empty."""
    return {g: [] for g in GROUPS}


class SharedMemory:
    def __init__(
        self,
        agent_name: str,
        config: SharedMemoryConfig,
        client: ShockfrontMemoryClient,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.agent_name = agent_name
        self.config = config
        self.client = client
        self._clock = clock
        self._down_until: float | None = None
        self._hmac_env_warned = False
        self._unreadable_warned: set[str] = set()
        self._types_cache: list[MemoryTypeInfo] | None = None
        self._types_ok_at: float | None = None
        self._types_failed_at: float | None = None
        self._types_error: SharedMemoryError | None = None
        self._types_lock: asyncio.Lock | None = None
        self._readable_checked = False

    # -- identity -------------------------------------------------------------------------

    def subject_for(self, context: Mapping[str, Any] | None) -> str | None:
        field = self.config.subject_from
        if not field or not context:
            return None
        value = context.get(field)
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            return None
        raw = str(value).strip()
        if not raw:
            return None
        hmac_key: str | None = None
        env = self.config.subject_hmac_key_env
        if env:
            hmac_key = os.environ.get(env, "").strip()
            if not hmac_key:
                # Never fall back to the unkeyed hash: the operator asked for a keyed one.
                if not self._hmac_env_warned:
                    self._hmac_env_warned = True
                    logger.error(
                        "agent %s: memory.shared.subject_hmac_key_env %s is empty or unset; "
                        "shared memory runs without a subject",
                        self.agent_name,
                        env,
                    )
                return None
        return subject_wire(raw, agent_name=self.agent_name, hmac_key=hmac_key)

    # -- types cache ----------------------------------------------------------------------

    def _fresh(self, now: float) -> bool:
        return self._types_ok_at is not None and now - self._types_ok_at < TYPES_TTL_S

    def _retry_blocked(self, now: float) -> bool:
        return self._types_failed_at is not None and now - self._types_failed_at < TYPES_RETRY_S

    async def _types(self) -> list[MemoryTypeInfo] | None:
        """All types from ``GET /types``, cached; the stale cache (or ``None``) on failure.

        When there is no cache after a failure, ``self._types_error`` holds the error."""
        if self._fresh(self._clock()):
            return self._types_cache
        if self._types_lock is None:
            self._types_lock = asyncio.Lock()
        async with self._types_lock:
            now = self._clock()
            if self._fresh(now) or self._retry_blocked(now):
                return self._types_cache
            try:
                types = await self.client.list_types()
            except SharedMemoryError as exc:
                self._types_failed_at = self._clock()
                self._types_error = exc
                logger.warning(
                    "agent %s: GET /types failed (%s)%s",
                    self.agent_name,
                    exc.code,
                    "; using the previous list" if self._types_cache is not None else "",
                )
                return self._types_cache
            self._types_cache = types
            self._types_ok_at = self._clock()
            self._types_failed_at = None
            self._types_error = None
            self._warn_unreadable_declared(types)
            return types

    def _warn_unreadable_declared(self, types: list[MemoryTypeInfo]) -> None:
        if self._readable_checked:
            return
        self._readable_checked = True
        readable = {t.name for t in types if t.read}
        missing = [e.type for e in self.config.read if e.type not in readable]
        if missing:
            logger.warning(
                "agent %s: memory.shared.read lists types the key cannot read: %s",
                self.agent_name,
                ", ".join(missing),
            )

    async def writable_types(self) -> list[MemoryTypeInfo] | None:
        types = await self._types()
        if types is None:
            return None
        return sorted((t for t in types if t.write is True), key=lambda t: t.name)

    def types_pending(self) -> bool:
        now = self._clock()
        if self._in_cooldown(now):
            return False
        return not self._fresh(now) and not self._retry_blocked(now)

    # -- read -----------------------------------------------------------------------------

    def _in_cooldown(self, now: float) -> bool:
        return self._down_until is not None and now < self._down_until

    def _fail(self, exc: SharedMemoryError, unreadable: list[str]) -> dict[str, list[dict]]:
        """Apply ``on_unavailable``: raise (closed) or warn and return nothing (open).

        ``unreadable`` names only the types whose own failure was ``not_granted`` /
        ``unknown_type``; a type that failed for another reason is never reported as
        unreadable."""
        if self.config.on_unavailable == "closed":
            raise SharedMemoryUnavailableError(
                f"Shockfront shared memory unavailable for agent {self.agent_name!r}: {exc.code}",
                code="shared_memory_unavailable",
                reason=exc.code,
                cause=exc,
            ) from exc
        logger.warning(
            "agent %s: shared memory read failed (%s); continuing without it",
            self.agent_name,
            exc.code,
        )
        new = [t for t in unreadable if t not in self._unreadable_warned]
        self._unreadable_warned.update(new)
        if new:
            logger.warning(
                "agent %s: shared memory types not readable with this key: %s",
                self.agent_name,
                ", ".join(new),
            )
        if isinstance(exc, (SharedMemoryUnavailableError, SharedMemoryAuthError)):
            self._down_until = self._clock() + UNAVAILABLE_COOLDOWN_S
        return empty_shared()

    async def _search_entry(
        self, entry: SharedReadEntry, query: str, session: str | None, subject: str | None
    ) -> SearchResult | SharedMemoryError:
        try:
            return await self.client.search(
                query=query,
                types=[entry.type],
                session=session,
                subject=subject,
                top_k=entry.top_k,
            )
        except SharedMemoryError as exc:
            return exc

    @staticmethod
    def _merge(results: list[SearchResult]) -> dict[str, list[dict]]:
        """Group by level, entries in YAML order within a level, each item id once."""
        out = empty_shared()
        seen: set[str] = set()
        for group in GROUPS:
            for res in results:
                for item in getattr(res, group):
                    if item.id in seen:
                        continue
                    seen.add(item.id)
                    out[group].append(
                        {
                            "type": item.type,
                            "content": item.content,
                            "version": item.version,
                            "status": item.status,
                            "confidence": item.confidence,
                            "source": item.source,
                        }
                    )
        return out

    async def read(
        self, *, query: str, session: str | None, subject: str | None
    ) -> dict[str, list[dict]]:
        entries = self.config.read
        query = query or ""
        if entries and not query.strip():
            return empty_shared()
        if self.config.on_unavailable == "open" and self._in_cooldown(self._clock()):
            return empty_shared()
        query = query[:MAX_QUERY_CHARS]
        wire_session = session_wire(session)

        if entries:
            outcomes = await asyncio.gather(
                *(self._search_entry(e, query, wire_session, subject) for e in entries)
            )
            failed = [
                (e, o) for e, o in zip(entries, outcomes, strict=True) if isinstance(o, Exception)
            ]
            if failed:
                unreadable = [e.type for e, o in failed if o.code in _UNREADABLE_CODES]
                return self._fail(failed[0][1], unreadable)
            return self._merge([o for o in outcomes if isinstance(o, SearchResult)])

        # Empty `read` (M10.15): rules only, when the key can read a rule type.
        types = await self._types()
        if types is None:
            if self._types_error is None:
                return empty_shared()
            return self._fail(self._types_error, [])
        if not any(t.read and t.type_class == "rule" for t in types):
            return empty_shared()
        try:
            result = await self.client.search(types=[], session=wire_session, subject=subject)
        except SharedMemoryError as exc:
            return self._fail(exc, [])
        return self._merge([result])

    async def aclose(self) -> None:
        await self.client.aclose()
