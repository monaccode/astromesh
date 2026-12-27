"""Session id of the agent run in flight.

A provider that talks to a session-aware gateway reads this and sends it on the
request. The value is the run's `session_id` when that id is already a valid
header value; otherwise it is `sha256-` plus the hex digest, so an arbitrary
session string never leaves the process as-is and the same run always maps to
the same header.
"""

from __future__ import annotations

import hashlib
import re
from contextvars import ContextVar, Token

SESSION_HEADER = "X-Shockfront-Session"
_VALID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_current: ContextVar[str | None] = ContextVar("astromesh_run_session", default=None)


def derive_session(session_id: object) -> str | None:
    """Header value for `session_id`, or None when there is no session."""
    if session_id is None:
        return None
    text = session_id if isinstance(session_id, str) else str(session_id)
    if not text:
        return None
    if _VALID.fullmatch(text) is not None:
        return text
    return "sha256-" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def bind_run_session(session_id: object) -> Token:
    """Bind `session_id` for the current task. Pair with `reset_run_session`."""
    return _current.set(derive_session(session_id))


def reset_run_session(token: Token) -> None:
    _current.reset(token)


def current_run_session() -> str | None:
    return _current.get()
