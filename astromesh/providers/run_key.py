"""Shockfront key of the agent run in flight.

A tenant run can carry its own key in the `connections` bundle (Nexus injects
that bundle from the tenant's sealed connections). The key lives only for the
run: it is not stored on the shared provider, not written to the trace, and not
logged. Outside a run, callers fall back to the process key.
"""

from __future__ import annotations

from contextvars import ContextVar, Token

CONNECTION_NAME = "shockfront"
_KEY_FIELDS = ("api_key", "key")

_current: ContextVar[str | None] = ContextVar("astromesh_run_shockfront_key", default=None)


def key_from_connections(connections: object) -> str | None:
    """Return the Shockfront key in a run bundle, or None.

    The bundle is keyed by connection name. The material may use ``api_key``
    (the documented field) or ``key``. Empty strings are ignored. The value is
    never included in the return path's errors.
    """
    if not isinstance(connections, dict):
        return None
    material = connections.get(CONNECTION_NAME)
    if not isinstance(material, dict):
        return None
    for field in _KEY_FIELDS:
        value = material.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def bind_run_key(key: str) -> Token:
    """Bind `key` for the current task. Pair with `reset_run_key`."""
    return _current.set(key)


def reset_run_key(token: Token) -> None:
    _current.reset(token)


def current_run_key() -> str | None:
    return _current.get()
