"""The built-in ``remember`` tool: the agent writes to Shockfront's shared memory.

The tool is registered at bootstrap hidden (``ToolDefinition.hidden``) so ``permissions`` and the
name-collision check see it; it reaches the model only once a run's ``preparar`` step has read
``GET /types`` and found at least one type this key can write. The handler never raises and
never logs content or keys: a failed write is an observation for the model, not a failed run
(contract M9.16, also under ``on_unavailable: closed``).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from astromesh.core.tools import ToolDefinition
from astromesh.errors import SharedMemoryError, SharedMemoryRejectedError
from astromesh.memory.shared.config import TYPE_NAME_RE
from astromesh.memory.shared.service import SharedMemory
from astromesh.memory.shared.shockfront import MemoryTypeInfo, session_wire

logger = logging.getLogger(__name__)

REMEMBER_TOOL_NAME = "remember"
MAX_KEY_CHARS = 128

_EMPTY_PARAMETERS: dict = {"type": "object", "properties": {}}


def build_remember_parameters(types: list[MemoryTypeInfo]) -> dict:
    formats = {t.format for t in types}
    if formats == {"text"}:
        content: dict = {"type": "string"}
    elif formats == {"json"}:
        content = {"type": "object"}
    else:
        content = {"anyOf": [{"type": "string"}, {"type": "object"}]}
    return {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": [t.name for t in types]},
            "content": content,
            "key": {"type": "string", "maxLength": MAX_KEY_CHARS},
        },
        "required": ["type", "content"],
    }


def _describe(t: MemoryTypeInfo) -> str:
    if t.type_class == "rule":
        klass = "rule, a proposal: always reviewed before it applies"
    else:
        klass = t.type_class
    shape = t.format if t.max_chars is None else f"{t.format}, max {t.max_chars} chars"
    notes = [klass, shape, f"scope {t.scope}"]
    if t.approval == "review" and t.type_class != "rule":
        notes.append("pending review")
    if t.mode == "upsert":
        notes.append("needs key")
    return f"- {t.name}: {'; '.join(notes)}"


def build_remember_description(types: list[MemoryTypeInfo]) -> str:
    return (
        "Save something worth remembering for later runs in the shared memory. "
        "Choose the type that fits; `key` names the entry of a type that needs one "
        "(writing the same key again updates it). Types:\n" + "\n".join(_describe(t) for t in types)
    )


def remember_trace_summary(arguments: Any) -> dict:
    """What a trace keeps of a ``remember`` call: never the content nor the key."""
    args = arguments if isinstance(arguments, dict) else {}
    type_name = args.get("type")
    content = args.get("content")
    if content is None:
        chars = 0
    elif isinstance(content, str):
        chars = len(content)
    else:
        compact = json.dumps(content, ensure_ascii=False, separators=(",", ":"), default=str)
        chars = len(compact)
    key = args.get("key")
    return {
        "type": type_name
        if isinstance(type_name, str) and re.fullmatch(TYPE_NAME_RE, type_name)
        else None,
        "key_present": isinstance(key, str) and bool(key),
        "content_chars": chars,
    }


def _invalid(message: str) -> dict:
    return {"error": f"memory.invalid_content: {message}"}


class RememberTool:
    wants_run_context = True

    def __init__(self, shared: SharedMemory) -> None:
        self.shared = shared

    @property
    def pendiente(self) -> bool:
        return self.shared.types_pending()

    async def preparar_tool(self, tool: ToolDefinition) -> None:
        """Take the writable types (cached by ``SharedMemory``) and show or hide the tool."""
        try:
            types = await self.shared.writable_types()
        except Exception:  # noqa: BLE001  (never fail a run for a tool that could not be prepared)
            logger.warning("agent %s: remember tool could not be prepared", self.shared.agent_name)
            return
        if types is None:
            return  # a failed fetch leaves the tool as it was (hidden if never fetched)
        tool.parameters = build_remember_parameters(types) if types else _EMPTY_PARAMETERS
        tool.description = build_remember_description(types) if types else ""
        tool.hidden = not types

    async def __call__(self, _run_context: dict | None = None, **arguments: Any) -> dict:
        try:
            return await self._remember(_run_context or {}, arguments)
        except SharedMemoryRejectedError as exc:
            return {"result": f"rejected: {exc.rule or exc.code}"}
        except SharedMemoryError as exc:
            return {"error": f"{exc.code}: {exc}"}
        except Exception as exc:  # noqa: BLE001  (a write never fails the run)
            logger.warning(
                "agent %s: remember failed (%s)", self.shared.agent_name, type(exc).__name__
            )
            return {"error": f"memory.unavailable: {type(exc).__name__}"}

    async def _remember(self, run_context: dict, arguments: dict) -> dict:
        types = await self.shared.writable_types()
        if types is None:
            return {"error": "memory.unavailable: the memory types could not be read"}
        type_name = arguments.get("type")
        by_name = {t.name: t for t in types}
        info = by_name.get(type_name) if isinstance(type_name, str) else None
        if info is None:
            return {"error": f"memory.not_granted: type {type_name!r} is not writable"}

        content = arguments.get("content")
        if info.format == "text":
            if not isinstance(content, str):
                return _invalid(f"type {info.name} takes text: content must be a string")
        elif isinstance(content, str):
            try:
                content = json.loads(content)
            except ValueError:
                return _invalid(f"type {info.name} takes JSON: content is not valid JSON")

        key: str | None = None
        if info.mode == "upsert":
            raw_key = arguments.get("key")
            if not isinstance(raw_key, str) or not 1 <= len(raw_key) <= MAX_KEY_CHARS:
                return _invalid(f"type {info.name} needs a key of 1 to {MAX_KEY_CHARS} characters")
            key = raw_key
        # An append-mode type has no key: one the model sent anyway is dropped.

        subject = run_context.get("shared_subject")
        memory_session = run_context.get("memory_session")
        if info.scope == "subject" and not subject:
            return _invalid(f"type {info.name} is per subject and this run has none")
        if info.scope == "session" and not memory_session:
            return _invalid(f"type {info.name} is per session and this run has none")
        if info.approval == "review" and not memory_session:
            # Like the edge: a write that waits for review stays visible to the session that
            # wrote it, so it needs one.
            return _invalid(f"type {info.name} is reviewed before it applies and needs a session")

        result = await self.shared.client.write(
            type=info.name,
            content=content,
            key=key,
            session=session_wire(memory_session),
            subject=subject,
        )
        if result.status == "active":
            return {"result": "stored (active)"}
        if result.status == "quarantined":
            return {"result": "stored (pending review)"}
        return {"result": f"stored ({result.status})"}
