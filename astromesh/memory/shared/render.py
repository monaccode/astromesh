"""How an agent's shared memory reaches the prompt.

``shared_memory`` is the dict ``{rules, facts, knowledge, preferences, episodes}`` (contract
M10.12); each item is ``{type, content, version, status, confidence, source}``. This module has
no engine import, so the docs can quote ``DEFAULT_SNIPPET`` as is.

Rules are always rendered (M10.12): when an agent's templates never read
``shared_memory.rules``, the engine appends ``render_rules_block(...)`` to the turn context.
"""

from __future__ import annotations

import re

from astromesh.core.prompt_engine import PromptEngine


def _block(group: str, heading: str) -> str:
    # One group: nothing at all (not even the heading) when the list is empty. Text content
    # prints as is; a `json` type's content (dict/list) prints as compact JSON with sorted
    # keys (`compact_json`, registered by PromptEngine), never as a Python repr.
    return (
        f"{{% if shared_memory.{group} %}}{heading}\n"
        f"{{% for m in shared_memory.{group} %}}- "
        "{{ m.content if m.content is string else m.content | compact_json }}"
        '{% if m.status == "quarantined" %} (pending review){% endif %}\n'
        "{% endfor %}\n{% endif %}"
    )


RULES_SNIPPET = _block("rules", "Rules (follow them):")

DEFAULT_SNIPPET = (
    RULES_SNIPPET
    + _block("facts", "Facts:")
    + _block("knowledge", "Knowledge:")
    + _block("preferences", "Preferences:")
    + _block("episodes", "Episodes (most recent first):")
)

_RULES_RE = re.compile(
    r"shared_memory\s*(?:\.\s*rules\b|\[\s*(['\"])rules\1\s*\]|\.\s*(?:items|values)\b)"
)

_engine = PromptEngine()


def render_rules_block(rules: list[dict]) -> str:
    """The rules block the engine appends to the turn context; ``""`` without rules."""
    if not rules:
        return ""
    return _engine.render(RULES_SNIPPET, {"shared_memory": {"rules": rules}}).strip()


def template_renders_rules(*templates: str) -> bool:
    """Whether any template reads ``shared_memory.rules`` (or iterates the whole dict).

    Textual on purpose: it runs at load time, before any value exists."""
    return any(_RULES_RE.search(t or "") for t in templates)
