"""Parsing of the optional ``spec.memory.shared`` section of an agent (``source: shockfront``)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from astromesh.errors import AgentConfigError
from astromesh.providers.shockfront import DEFAULT_KEY_ENV

logger = logging.getLogger(__name__)

DEFAULT_MEMORY_ENDPOINT = "https://gw.shockfront.ai/memory/v1"
SHARED_KEYS = frozenset(
    {
        "source",
        "endpoint",
        "api_key_env",
        "subject_from",
        "subject_hmac_key_env",
        "read",
        "remember_tool",
        "on_unavailable",
        "timeout",
    }
)
RESERVED_KEYS = frozenset({"extract"})
READ_ENTRY_KEYS = frozenset({"type", "top_k"})
TYPE_NAME_RE = r"^[a-z0-9][a-z0-9-]{0,62}$"
MAX_READ_ENTRIES = 8
MAX_TOP_K = 20
DEFAULT_TOP_K = 5
DEFAULT_TIMEOUT = 10.0


@dataclass(frozen=True)
class SharedReadEntry:
    type: str
    top_k: int = DEFAULT_TOP_K


@dataclass(frozen=True)
class SharedMemoryConfig:
    source: str
    endpoint: str
    api_key_env: str
    subject_from: str | None
    subject_hmac_key_env: str | None
    read: tuple[SharedReadEntry, ...]
    remember_tool: bool
    on_unavailable: Literal["open", "closed"]
    timeout: float


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _opt_str(agent: str, raw: dict, key: str) -> str | None:
    v = raw.get(key)
    if v is None:
        return None
    if not isinstance(v, str) or not v.strip():
        raise AgentConfigError(f"agent {agent}: memory.shared.{key} must be a non-empty string")
    return v.strip()


_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def _warn_plain_http(agent: str, endpoint: str) -> None:
    """A plain ``http://`` endpoint off this machine sends ``X-Shockfront-Key`` unencrypted."""
    parts = urlsplit(endpoint)
    if parts.scheme.lower() != "http":
        return
    try:
        host = (parts.hostname or "").lower()
    except ValueError:
        host = ""
    if host not in _LOCAL_HOSTS:
        logger.warning(
            "agent %s: memory.shared.endpoint uses plain http:// to %s; the Shockfront key "
            "would travel unencrypted (use https://)",
            agent,
            host or "an unknown host",
        )


def _parse_read(agent: str, raw: object) -> tuple[SharedReadEntry, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise AgentConfigError(f"agent {agent}: memory.shared.read must be a list")
    if len(raw) > MAX_READ_ENTRIES:
        raise AgentConfigError(
            f"agent {agent}: memory.shared.read has {len(raw)} entries; at most "
            f"{MAX_READ_ENTRIES} are allowed"
        )
    entries: list[SharedReadEntry] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise AgentConfigError(
                f"agent {agent}: memory.shared.read entries must be mappings with type/top_k"
            )
        extra = sorted(str(k) for k in item if k not in READ_ENTRY_KEYS)
        if extra:
            raise AgentConfigError(
                f"agent {agent}: memory.shared.read entry has unknown key(s) {extra}; "
                f"allowed: {sorted(READ_ENTRY_KEYS)}"
            )
        t = item.get("type")
        if not isinstance(t, str) or not re.match(TYPE_NAME_RE, t):
            raise AgentConfigError(
                f"agent {agent}: memory.shared.read type {t!r} is invalid; "
                f"it must match {TYPE_NAME_RE}"
            )
        if t in seen:
            raise AgentConfigError(f"agent {agent}: memory.shared.read has duplicate type {t!r}")
        seen.add(t)
        top_k = item.get("top_k", DEFAULT_TOP_K)
        if not _is_int(top_k) or not 1 <= top_k <= MAX_TOP_K:
            raise AgentConfigError(
                f"agent {agent}: memory.shared.read top_k for {t!r} must be an integer "
                f"between 1 and {MAX_TOP_K}"
            )
        entries.append(SharedReadEntry(type=t, top_k=top_k))
    return tuple(entries)


def parse_shared_config(agent_name: str, raw: object) -> SharedMemoryConfig | None:
    """Validate ``spec.memory.shared``; ``None`` when the section is absent."""
    if raw is None:
        return None
    a = agent_name
    if not isinstance(raw, dict):
        raise AgentConfigError(f"agent {a}: memory.shared must be a mapping")
    if any(k in raw for k in RESERVED_KEYS):
        raise AgentConfigError(
            f"agent {a}: memory.shared.extract is reserved: available in a later release"
        )
    unknown = sorted(str(k) for k in raw if k not in SHARED_KEYS)
    if unknown:
        raise AgentConfigError(
            f"agent {a}: memory.shared has unknown key(s) {unknown}; allowed: {sorted(SHARED_KEYS)}"
        )
    source = raw.get("source")
    if source is None:
        raise AgentConfigError(f"agent {a}: memory.shared.source is required (use 'shockfront')")
    if source != "shockfront":
        raise AgentConfigError(
            f"agent {a}: memory.shared.source {source!r} is not supported; only 'shockfront'"
        )

    endpoint = _opt_str(a, raw, "endpoint") or DEFAULT_MEMORY_ENDPOINT
    if not re.match(r"^https?://[^/\s]+", endpoint):
        raise AgentConfigError(
            f"agent {a}: memory.shared.endpoint must be an http(s) URL, got {endpoint!r}"
        )
    endpoint = endpoint.rstrip("/")
    _warn_plain_http(a, endpoint)

    subject_from = _opt_str(a, raw, "subject_from")
    if subject_from is not None and subject_from.startswith("_"):
        raise AgentConfigError(
            f"agent {a}: memory.shared.subject_from {subject_from!r} is reserved "
            "(keys starting with '_' are internal)"
        )

    remember_tool = raw.get("remember_tool", False)
    if not isinstance(remember_tool, bool):
        raise AgentConfigError(f"agent {a}: memory.shared.remember_tool must be true or false")

    on_unavailable = raw.get("on_unavailable", "open")
    if on_unavailable not in ("open", "closed"):
        raise AgentConfigError(
            f"agent {a}: memory.shared.on_unavailable must be 'open' or 'closed', "
            f"got {on_unavailable!r}"
        )

    timeout = raw.get("timeout", DEFAULT_TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise AgentConfigError(f"agent {a}: memory.shared.timeout must be a positive number")

    read = _parse_read(a, raw.get("read"))

    cfg = SharedMemoryConfig(
        source="shockfront",
        endpoint=endpoint,
        api_key_env=_opt_str(a, raw, "api_key_env") or DEFAULT_KEY_ENV,
        subject_from=subject_from,
        subject_hmac_key_env=_opt_str(a, raw, "subject_hmac_key_env"),
        read=read,
        remember_tool=remember_tool,
        on_unavailable=on_unavailable,
        timeout=float(timeout),
    )
    if not read and not remember_tool:
        logger.warning(
            "agent %s: memory.shared declares neither read entries nor remember_tool; "
            "only rules are read",
            a,
        )
    return cfg
