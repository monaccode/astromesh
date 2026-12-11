"""Shared memory stays out of traces (plan 11c Global Constraint).

The model gets the whole prompt; the trace (`llm.complete` / `tool.call` spans) gets
`[shared memory: N items]` instead of the rendered block, and a `remember` call is summarized as
`{type, key_present, content_chars}`. The runtime is real (YAML on disk), the edge is respx, the
router is a stub and the pattern calls `model_fn` / `tool_fn` once each.
"""

import json
from unittest.mock import AsyncMock

import httpx
import pytest

from astromesh.memory.shared.remember import remember_trace_summary
from astromesh.memory.shared.render import DEFAULT_SNIPPET
from astromesh.orchestration.patterns import with_turn_context
from astromesh.providers.base import CompletionResponse
from astromesh.runtime.engine import _redact_remember_calls, _redact_shared_block
from tests.test_shared_memory_engine import (  # noqa: F401
    AGENT,
    BASE,
    SHARED,
    SYSTEM,
    _agente,
    _grouped,
    _item,
    _key,
    _runtime,
    _span,
)

RULE_TEXT = "SECRETO-REGLA no prometas reembolsos"
PREF_TEXT = "SECRETO-PREF prefiere email"
SECRETS = ("SECRETO-REGLA", "SECRETO-PREF")
REMEMBER_ARGS = {"type": "preferencia-cliente", "content": "SECRETO-NUEVO", "key": "CLAVE-X"}
TYPES = {
    "types": [
        {
            "name": "preferencia-cliente",
            "format": "text",
            "scope": "subject",
            "approval": "auto",
            "mode": "upsert",
            "read": True,
            "write": True,
            "delete": False,
            "class": "preference",
        }
    ]
}


def _search():
    return _grouped(
        rules=[_item("r1", RULE_TEXT, cls="rule", type_="politica")],
        preferences=[_item("p1", PREF_TEXT, cls="preference")],
    )


def _edge(respx_mock):
    respx_mock.post(f"{BASE}/search").mock(return_value=_search())
    respx_mock.get(f"{BASE}/types").mock(return_value=httpx.Response(200, json=TYPES))
    return respx_mock.post(f"{BASE}/write").mock(
        return_value=httpx.Response(
            200, json={"id": "d1", "version": 1, "status": "active", "findings": []}
        )
    )


async def _run(agente, *, delivery="message", call_tool=True):
    """One model call (answering a `remember` tool call) and one tool call; returns the trace
    and the messages the model really got."""
    route = AsyncMock(
        return_value=CompletionResponse(
            content="ok",
            model="m",
            provider="p",
            usage={},
            latency_ms=1.0,
            cost=0.0,
            tool_calls=[
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "remember", "arguments": json.dumps(REMEMBER_ARGS)},
                }
            ],
        )
    )
    agente._routers["default"].route = route
    if delivery == "system":
        agente._pattern.consumes_turn_context = False

    async def fake_execute(query, context, model_fn, tool_fn, tools, max_iterations=10):
        turn = context.get("_turn_context")
        await model_fn([{"role": "user", "content": with_turn_context(query, turn)}], tools)
        if call_tool:
            await tool_fn("remember", dict(REMEMBER_ARGS))
        return {"answer": "listo", "steps": []}

    agente._pattern.execute = fake_execute
    result = await agente.run("hola", session_id="s1", context={"user_id": "u-1"})
    sent = route.call_args.args[0]
    return result["trace"], json.dumps(sent, ensure_ascii=False)


def _no_secrets(text: str, *, remember: bool = True) -> None:
    for secret in (*SECRETS, *(("SECRETO-NUEVO", "CLAVE-X") if remember else ())):
        assert secret not in text, secret


# -- through the engine ----------------------------------------------------------------------


@pytest.mark.respx(assert_all_called=False)
async def test_turn_context_as_message_is_redacted_in_the_trace(tmp_path, respx_mock):
    write = _edge(respx_mock)
    shared = {**SHARED, "remember_tool": True}
    rt = await _runtime(tmp_path, _agente(shared, context="Contexto:\n" + DEFAULT_SNIPPET))
    trace, sent = await _run(rt._agents[AGENT])

    # The model gets everything.
    assert all(s in sent for s in SECRETS)
    llm = _span(trace, "llm.complete")["attributes"]
    assert "[shared memory: 2 items]" in llm["input_messages"]
    assert "Contexto:" in llm["input_messages"]
    assert "hola" in llm["input_messages"]
    assert llm["prompt"] == SYSTEM
    (call,) = llm["tool_calls"]
    assert call["name"] == "remember"
    assert call["arguments"] == {
        "type": "preferencia-cliente",
        "key_present": True,
        "content_chars": len("SECRETO-NUEVO"),
    }
    tool = _span(trace, "tool.call")["attributes"]
    assert tool["tool_args"] == call["arguments"]
    assert write.call_count == 1  # the write itself got the real arguments
    assert json.loads(write.calls[0].request.content)["content"] == "SECRETO-NUEVO"
    _no_secrets(json.dumps(trace, ensure_ascii=False))


@pytest.mark.respx(assert_all_called=False)
async def test_turn_context_in_system_prompt_is_redacted(tmp_path, respx_mock):
    _edge(respx_mock)
    rt = await _runtime(tmp_path, _agente(SHARED, context=DEFAULT_SNIPPET + "\nFin."))
    trace, sent = await _run(rt._agents[AGENT], delivery="system", call_tool=False)

    assert all(s in sent for s in SECRETS)
    prompt = _span(trace, "llm.complete")["attributes"]["prompt"]
    assert prompt.startswith(f"{SYSTEM}\n\n[shared memory: 2 items]\n")
    assert prompt.endswith("\nFin.")
    _no_secrets(json.dumps(trace, ensure_ascii=False), remember=False)


@pytest.mark.respx(assert_all_called=False)
async def test_shared_memory_in_the_system_template_is_redacted(tmp_path, respx_mock):
    _edge(respx_mock)
    system = "Arriba.\n" + DEFAULT_SNIPPET + "Abajo."
    rt = await _runtime(tmp_path, _agente(SHARED, system=system))
    trace, sent = await _run(rt._agents[AGENT], call_tool=False)

    assert all(s in sent for s in SECRETS)
    prompt = _span(trace, "llm.complete")["attributes"]["prompt"]
    assert prompt.startswith("Arriba.\n[shared memory: 2 items]")
    assert prompt.endswith("Abajo.")
    _no_secrets(json.dumps(trace, ensure_ascii=False), remember=False)


@pytest.mark.parametrize("where", ["system", "context"])
@pytest.mark.respx(assert_all_called=False)
async def test_memory_dot_shared_is_redacted_too(tmp_path, respx_mock, where):
    """The items are also reachable as `memory.shared`: the trace hides them there too."""
    _edge(respx_mock)
    template = "Antes.\n{{ memory.shared }}\nDespues."
    agent = (
        _agente(SHARED, system=template) if where == "system" else _agente(SHARED, context=template)
    )
    rt = await _runtime(tmp_path, agent)
    trace, sent = await _run(rt._agents[AGENT], call_tool=False)

    assert all(s in sent for s in SECRETS)  # the real prompt is unchanged
    llm = _span(trace, "llm.complete")["attributes"]
    attr = llm["prompt"] if where == "system" else llm["input_messages"]
    assert "Antes.\n[shared memory: 2 items]" in attr
    _no_secrets(json.dumps(trace, ensure_ascii=False), remember=False)


@pytest.mark.respx(assert_all_called=False)
async def test_rules_appended_by_the_engine_are_redacted(tmp_path, respx_mock):
    """A template that never reads the rules: the engine appends them, the trace hides them."""
    _edge(respx_mock)
    rt = await _runtime(tmp_path, _agente(SHARED, context="Solo esto."))
    trace, sent = await _run(rt._agents[AGENT], call_tool=False)

    assert "SECRETO-REGLA" in sent
    entrada = _span(trace, "llm.complete")["attributes"]["input_messages"]
    assert entrada.startswith("Solo esto.\n\n[shared memory: 2 items]")
    _no_secrets(json.dumps(trace, ensure_ascii=False), remember=False)


@pytest.mark.respx(assert_all_called=False)
async def test_agent_without_shared_memory_traces_unchanged(tmp_path, respx_mock):
    rt = await _runtime(tmp_path, _agente(context="Contexto fijo."))
    agente = rt._agents[AGENT]

    async def tool_ok(name, args, context=None):
        return {"ok": True}

    agente._tools.execute = tool_ok
    trace, _ = await _run(agente)

    llm = _span(trace, "llm.complete")["attributes"]
    assert llm["prompt"] == SYSTEM
    assert llm["input_messages"] == "Contexto fijo.\n\nhola"
    # Without memory.shared a tool named `remember` is just any tool: its args stay.
    assert llm["tool_calls"][0]["arguments"] == REMEMBER_ARGS
    assert _span(trace, "tool.call")["attributes"]["tool_args"] == REMEMBER_ARGS


@pytest.mark.respx(assert_all_called=False)
async def test_shared_without_items_leaves_the_prompt_alone(tmp_path, respx_mock):
    respx_mock.post(f"{BASE}/search").mock(return_value=_grouped())
    rt = await _runtime(tmp_path, _agente(SHARED, context="Ctx.\n" + DEFAULT_SNIPPET))
    trace, _ = await _run(rt._agents[AGENT], call_tool=False)
    llm = _span(trace, "llm.complete")["attributes"]
    assert llm["input_messages"] == "Ctx.\n\nhola"
    assert "shared memory" not in llm["prompt"]


# -- helpers ---------------------------------------------------------------------------------


def test_redact_shared_block_whole_lines_and_no_change():
    without = "a\nb\nc"
    real = "a\nb\n- secreto.\n- otro\nc"
    assert _redact_shared_block(real, without, 2) == "a\nb\n[shared memory: 2 items]\nc"
    assert _redact_shared_block(without, without, 0) == without
    # Content inside a line: the whole line goes.
    assert _redact_shared_block("x: SECRETO y", "x:  y", 1) == "[shared memory: 1 items]"


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (REMEMBER_ARGS, {"type": "preferencia-cliente", "key_present": True, "content_chars": 13}),
        (
            {"type": "t", "content": {"a": 1}},
            {"type": "t", "key_present": False, "content_chars": 7},
        ),
        (
            {"type": "No Valido!", "content": None, "key": ""},
            {
                "type": None,
                "key_present": False,
                "content_chars": 0,
            },
        ),
        ("not-a-dict", {"type": None, "key_present": False, "content_chars": 0}),
    ],
)
def test_remember_trace_summary(args, expected):
    assert remember_trace_summary(args) == expected


def test_redact_remember_calls_formats():
    calls = [
        {"id": "1", "name": "remember", "arguments": json.dumps(REMEMBER_ARGS)},
        {"id": "2", "name": "remember", "input": REMEMBER_ARGS, "extra": "CLAVE-X"},
        {"raw": f"remember {REMEMBER_ARGS}"},
        {"id": "3", "name": "otra", "arguments": {"x": 1}},
    ]
    out = _redact_remember_calls(calls)
    _no_secrets(json.dumps(out))
    assert out[0]["arguments"]["content_chars"] == 13
    assert out[1]["arguments"]["key_present"] is True
    assert out[3] == calls[3]
