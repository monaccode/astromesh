"""The built-in `remember` tool (memory.shared.remember_tool): schema, visibility, results.

The edge is respx. Engine-level tests build a real runtime from YAML (helpers of
`test_shared_memory_engine.py`); handler-level tests build a `SharedMemory` directly.
"""

import json
import logging

import httpx
import pytest
import respx

from astromesh.core.tools import ToolRegistry
from astromesh.memory.shared.config import parse_shared_config
from astromesh.memory.shared.remember import (
    REMEMBER_TOOL_NAME,
    RememberTool,
    build_remember_description,
    build_remember_parameters,
)
from astromesh.memory.shared.service import TYPES_RETRY_S, SharedMemory
from astromesh.memory.shared.shockfront import MemoryTypeInfo, ShockfrontMemoryClient, session_wire
from tests.test_shared_memory_engine import SHARED, _agente, _key, _runtime  # noqa: F401

BASE = "https://edge.test/memory/v1"
AGENT = "soporte"

PREF = MemoryTypeInfo(
    name="preferencia-cliente",
    format="text",
    scope="subject",
    approval="auto",
    mode="upsert",
    read=True,
    write=True,
    delete=False,
    type_class="preference",
    max_chars=2000,
)
LEARN = MemoryTypeInfo(
    name="aprendizaje-soporte",
    format="json",
    scope="agent",
    approval="review",
    mode="append",
    read=True,
    write=True,
    delete=False,
    type_class="fact",
    schema={"type": "object"},
)
TYPES = [LEARN, PREF]
FULL_CTX = {"memory_session": "s1", "shared_subject": "s1:abc"}


def _row(t: MemoryTypeInfo, write=None) -> dict:
    return {
        "name": t.name,
        "format": t.format,
        "scope": t.scope,
        "approval": t.approval,
        "mode": t.mode,
        "read": t.read,
        "write": t.write if write is None else write,
        "delete": False,
        "class": t.type_class,
        **({"max_chars": t.max_chars} if t.max_chars else {}),
        **({"schema": t.schema} if t.schema else {}),
    }


def _types_response(*types: MemoryTypeInfo, write=None):
    return httpx.Response(200, json={"types": [_row(t, write) for t in types]})


_EMPTY_SEARCH = httpx.Response(
    200,
    json={
        "rules": [],
        "facts": [],
        "knowledge": [],
        "preferences": [],
        "episodes": [],
        "trace_id": "t",
    },
)


def _written(status="active"):
    return httpx.Response(200, json={"id": "d1", "version": 1, "status": status, "findings": []})


def _error(status, code, message="boom", rule=None):
    err = {"code": code, "message": message}
    if rule:
        err["rule"] = rule
    return httpx.Response(status, json={"error": err})


def _shared(on_unavailable="open", clock=None) -> SharedMemory:
    config = parse_shared_config(
        AGENT,
        {
            "source": "shockfront",
            "endpoint": BASE,
            "remember_tool": True,
            "on_unavailable": on_unavailable,
        },
    )
    kwargs = {"clock": clock} if clock else {}
    return SharedMemory(AGENT, config, ShockfrontMemoryClient(endpoint=BASE), **kwargs)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", "sf_live_test")


def _bodies(route):
    return [json.loads(c.request.content) for c in route.calls]


# -- schema -------------------------------------------------------------------------------


def test_parameters_enum_and_content_shape():
    p = build_remember_parameters(TYPES)
    assert p["properties"]["type"]["enum"] == ["aprendizaje-soporte", "preferencia-cliente"]
    assert p["properties"]["content"] == {"anyOf": [{"type": "string"}, {"type": "object"}]}
    assert p["properties"]["key"] == {"type": "string", "maxLength": 128}
    assert p["required"] == ["type", "content"]
    assert build_remember_parameters([PREF])["properties"]["content"] == {"type": "string"}
    assert build_remember_parameters([LEARN])["properties"]["content"] == {"type": "object"}


async def test_a_type_with_write_false_is_absent_from_the_enum():
    shared = _shared()
    tool = RememberTool(shared)
    registry = ToolRegistry()
    registry.register_internal(
        name=REMEMBER_TOOL_NAME,
        handler=tool,
        description="",
        parameters={"type": "object", "properties": {}},
        hidden=True,
    )
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(
            return_value=httpx.Response(
                200, json={"types": [_row(LEARN, write=False), _row(PREF, write=True)]}
            )
        )
        await registry.preparar()
    (schema,) = registry.get_tool_schemas()
    assert schema["function"]["parameters"]["properties"]["type"]["enum"] == ["preferencia-cliente"]


def test_description_has_one_line_per_type_with_its_traits():
    rule = MemoryTypeInfo(**{**LEARN.__dict__, "name": "politica", "type_class": "rule"})
    lines = build_remember_description([rule, LEARN, PREF]).splitlines()
    by_type = {ln.split(":")[0].removeprefix("- "): ln for ln in lines if ln.startswith("- ")}
    assert len(by_type) == 3
    assert "a proposal: always reviewed before it applies" in by_type["politica"]
    assert "pending review" in by_type["aprendizaje-soporte"]
    assert "pending review" not in by_type["preferencia-cliente"]
    assert "needs key" in by_type["preferencia-cliente"]
    assert "needs key" not in by_type["aprendizaje-soporte"]
    assert "text, max 2000 chars" in by_type["preferencia-cliente"]
    assert "json" in by_type["aprendizaje-soporte"]
    assert "scope agent" in by_type["aprendizaje-soporte"]
    assert "fact" in by_type["aprendizaje-soporte"]
    assert "preference" in by_type["preferencia-cliente"]


# -- visibility through the engine ---------------------------------------------------------


def _remember_agent(**extra):
    return _agente(shared={**SHARED, "remember_tool": True, **extra})


async def _run_capturing_tools(agente, **kwargs):
    seen: dict = {}

    async def fake_execute(query, context, model_fn, tool_fn, tools, max_iterations=10):
        seen["tools"] = tools
        seen["tool_fn"] = tool_fn
        return {"answer": "listo", "steps": []}

    agente._pattern.execute = fake_execute
    kwargs.setdefault("session_id", "s1")
    await agente.run("hola", **kwargs)
    return seen


def _names(seen):
    return [t["function"]["name"] for t in seen["tools"]]


@pytest.mark.respx(assert_all_called=False)
async def test_tool_visible_only_after_types_with_a_writable_type(tmp_path, respx_mock):
    types = respx_mock.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
    respx_mock.post(f"{BASE}/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "rules": [],
                "facts": [],
                "knowledge": [],
                "preferences": [],
                "episodes": [],
                "trace_id": "t",
            },
        )
    )
    runtime = await _runtime(tmp_path, _remember_agent())
    agente = runtime._agents[AGENT]

    # At bootstrap: registered, hidden, no schema, and no request to the edge yet.
    tool = agente._tools._tools[REMEMBER_TOOL_NAME]
    assert tool.hidden is True
    assert agente._tools.get_tool_schemas() == []
    assert types.call_count == 0

    seen = await _run_capturing_tools(agente)
    assert types.call_count == 1
    assert _names(seen) == [REMEMBER_TOOL_NAME]
    enum = seen["tools"][0]["function"]["parameters"]["properties"]["type"]["enum"]
    assert enum == ["aprendizaje-soporte", "preferencia-cliente"]

    # Fresh cache: the next run does not ask again.
    await _run_capturing_tools(agente)
    assert types.call_count == 1


@pytest.mark.respx(assert_all_called=False)
async def test_agent_without_a_writable_type_never_offers_remember(tmp_path, respx_mock):
    respx_mock.get(f"{BASE}/types").mock(return_value=_types_response(PREF, write=False))
    respx_mock.post(f"{BASE}/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "rules": [],
                "facts": [],
                "knowledge": [],
                "preferences": [],
                "episodes": [],
                "trace_id": "t",
            },
        )
    )
    runtime = await _runtime(tmp_path, _remember_agent())
    agente = runtime._agents[AGENT]
    seen = await _run_capturing_tools(agente)
    assert REMEMBER_TOOL_NAME not in _names(seen)
    assert agente._tools._tools[REMEMBER_TOOL_NAME].hidden is True
    # And a call to it, even forced, finds no tool.
    out = await agente._tools.execute(REMEMBER_TOOL_NAME, {"type": "x", "content": "y"}, {})
    assert out == {"error": "Tool 'remember' not found"}


@pytest.mark.respx(assert_all_called=False)
async def test_types_fetch_failure_keeps_tool_hidden_and_run_ok(tmp_path, respx_mock):
    types = respx_mock.get(f"{BASE}/types").mock(return_value=_error(503, "memory.unavailable"))
    respx_mock.post(f"{BASE}/search").mock(return_value=_EMPTY_SEARCH)
    runtime = await _runtime(tmp_path, _remember_agent())
    agente = runtime._agents[AGENT]

    seen = await _run_capturing_tools(agente)
    assert REMEMBER_TOOL_NAME not in _names(seen)
    first = types.call_count
    assert first >= 1

    # Second run inside the retry window: no new GET /types.
    seen = await _run_capturing_tools(agente)
    assert REMEMBER_TOOL_NAME not in _names(seen)
    assert types.call_count == first


async def test_failed_refresh_keeps_the_tool_as_it_was():
    now = [0.0]
    shared = _shared(clock=lambda: now[0])
    tool = RememberTool(shared)
    registry = ToolRegistry()
    registry.register_internal(
        name=REMEMBER_TOOL_NAME,
        handler=tool,
        description="",
        parameters={"type": "object", "properties": {}},
        hidden=True,
    )
    with respx.mock(assert_all_called=False) as m:
        route = m.get(f"{BASE}/types").mock(return_value=_types_response(PREF))
        await registry.preparar()
        assert [s["function"]["name"] for s in registry.get_tool_schemas()] == ["remember"]
        assert tool.pendiente is False

        now[0] = 301.0  # TTL (300 s) expired
        assert tool.pendiente is True
        route.mock(return_value=_error(503, "memory.unavailable"))
        await registry.preparar()
        # The failed refresh leaves the previous list in place, and does not retry for 30 s.
        assert [s["function"]["name"] for s in registry.get_tool_schemas()] == ["remember"]
        assert tool.pendiente is False
        now[0] += TYPES_RETRY_S + 1
        assert tool.pendiente is True


# -- results ------------------------------------------------------------------------------


async def _call(shared, args, ctx=FULL_CTX):
    return await RememberTool(shared)(_run_context=ctx, **args)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("active", {"result": "stored (active)"}),
        ("quarantined", {"result": "stored (pending review)"}),
        ("reinforced", {"result": "stored (reinforced)"}),
        ("archived", {"result": "stored (archived)"}),
    ],
)
async def test_remember_results(status, expected):
    shared = _shared()
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        write = m.post(f"{BASE}/write").mock(return_value=_written(status))
        out = await _call(
            shared, {"type": "preferencia-cliente", "content": "prefiere email", "key": "canal"}
        )
    assert out == expected
    assert _bodies(write) == [
        {
            "type": "preferencia-cliente",
            "content": "prefiere email",
            "key": "canal",
            "session": session_wire("s1"),
            "subject": "s1:abc",
        }
    ]


async def test_session_is_sent_hashed_when_outside_the_wire_charset():
    shared = _shared()
    ctx = {"memory_session": "chat con espacios/1", "shared_subject": "s1:abc"}
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        write = m.post(f"{BASE}/write").mock(return_value=_written())
        await _call(shared, {"type": "aprendizaje-soporte", "content": {"a": 1}}, ctx)
    (body,) = _bodies(write)
    assert body["session"] == session_wire("chat con espacios/1")
    assert body["session"].startswith("x1:")


async def test_append_type_drops_the_key_the_model_sent():
    shared = _shared()
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        write = m.post(f"{BASE}/write").mock(return_value=_written())
        out = await _call(
            shared, {"type": "aprendizaje-soporte", "content": {"a": 1}, "key": "inventada"}
        )
    assert out == {"result": "stored (active)"}
    assert "key" not in _bodies(write)[0]


@pytest.mark.parametrize("on_unavailable", ["open", "closed"])
async def test_remember_rejected_and_other_errors(on_unavailable):
    shared = _shared(on_unavailable=on_unavailable)
    args = {"type": "preferencia-cliente", "content": "x", "key": "k"}
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        write = m.post(f"{BASE}/write")

        write.mock(return_value=_error(422, "memory.rejected", "no", rule="detector.injection"))
        assert await _call(shared, args) == {"result": "rejected: detector.injection"}

        write.mock(return_value=_error(429, "memory.quota_exceeded", "cupo"))
        out = await _call(shared, args)
        assert out == {"error": "memory.quota_exceeded: cupo"}

        write.mock(side_effect=httpx.ConnectError("down"))
        out = await _call(shared, args)
        assert out["error"].startswith("memory.transport: ")

        write.mock(return_value=_error(503, "memory.unavailable", "caido"))
        out = await _call(shared, args)
        assert out["error"].startswith("memory.unavailable: ")


async def test_remember_rejected_without_a_rule_names_the_code_never_none():
    shared = _shared()
    args = {"type": "preferencia-cliente", "content": "x", "key": "k"}
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        m.post(f"{BASE}/write").mock(return_value=_error(422, "memory.rejected", "no"))
        out = await _call(shared, args)
    assert out == {"result": "rejected: memory.rejected"}
    assert "None" not in out["result"]


async def test_remember_unexpected_exception_never_escapes(caplog):
    shared = _shared()

    async def boom(**kwargs):
        raise ZeroDivisionError("secreto-del-contenido")

    shared.client.write = boom
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        with caplog.at_level(logging.DEBUG):
            out = await _call(shared, {"type": "preferencia-cliente", "content": "x", "key": "k"})
    assert out == {"error": "memory.unavailable: ZeroDivisionError"}
    assert "secreto-del-contenido" not in caplog.text


async def test_remember_when_types_cannot_be_read_is_an_error_result():
    shared = _shared(on_unavailable="closed")
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_error(503, "memory.unavailable"))
        write = m.post(f"{BASE}/write").mock(return_value=_written())
        out = await _call(shared, {"type": "preferencia-cliente", "content": "x", "key": "k"})
    assert out["error"].startswith("memory.unavailable: ")
    assert write.call_count == 0


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({"type": "no-existe", "content": "x"}, "memory.not_granted"),
        ({"content": "x"}, "memory.not_granted"),
        (
            {"type": "preferencia-cliente", "content": {"a": 1}, "key": "k"},
            "memory.invalid_content",
        ),
        ({"type": "preferencia-cliente", "content": "x"}, "memory.invalid_content"),
        ({"type": "preferencia-cliente", "content": "x", "key": ""}, "memory.invalid_content"),
        (
            {"type": "preferencia-cliente", "content": "x", "key": "k" * 129},
            "memory.invalid_content",
        ),
        ({"type": "aprendizaje-soporte", "content": "{no json"}, "memory.invalid_content"),
    ],
)
async def test_remember_local_validation_no_request(args, code):
    shared = _shared()
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        write = m.post(f"{BASE}/write").mock(return_value=_written())
        out = await _call(shared, args)
    assert list(out) == ["error"]
    assert out["error"].startswith(f"{code}: ")
    assert write.call_count == 0


async def test_remember_subject_type_without_subject_no_request():
    shared = _shared()
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        write = m.post(f"{BASE}/write").mock(return_value=_written())
        out = await _call(
            shared,
            {"type": "preferencia-cliente", "content": "x", "key": "k"},
            {"memory_session": "s1"},
        )
        assert out["error"].startswith("memory.invalid_content: ")
        assert write.call_count == 0

        # A valid JSON string for a json type is parsed before it is sent.
        out = await _call(shared, {"type": "aprendizaje-soporte", "content": '{"tema": "envíos"}'})
    assert out == {"result": "stored (active)"}
    assert _bodies(write)[0]["content"] == {"tema": "envíos"}


async def test_remember_session_type_without_session_no_request():
    session_type = MemoryTypeInfo(**{**LEARN.__dict__, "name": "nota", "scope": "session"})
    shared = _shared()
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(session_type))
        write = m.post(f"{BASE}/write").mock(return_value=_written())
        out = await _call(shared, {"type": "nota", "content": {"a": 1}}, {"shared_subject": "x"})
    assert out["error"].startswith("memory.invalid_content: ")
    assert write.call_count == 0


# -- engine wiring ---------------------------------------------------------------------------


async def test_yaml_tool_named_remember_is_refused(tmp_path):
    config = _remember_agent()
    config["spec"]["tools"] = [{"name": "remember", "type": "client", "description": "del cliente"}]
    runtime = await _runtime(tmp_path, config, expect=False)
    assert AGENT not in runtime._agents
    assert runtime._agent_status[AGENT] == "draft"
    assert "remember" in runtime._agent_errors[AGENT]
    assert "AgentConfigError" in runtime._agent_errors[AGENT]


async def test_without_remember_tool_nothing_is_registered(tmp_path):
    runtime = await _runtime(tmp_path, _agente(shared=SHARED))
    assert REMEMBER_TOOL_NAME not in runtime._agents[AGENT]._tools._tools


@pytest.mark.respx(assert_all_called=False)
async def test_permissions_can_deny_remember(tmp_path, respx_mock):
    types = respx_mock.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
    respx_mock.post(f"{BASE}/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "rules": [],
                "facts": [],
                "knowledge": [],
                "preferences": [],
                "episodes": [],
                "trace_id": "t",
            },
        )
    )
    write = respx_mock.post(f"{BASE}/write").mock(return_value=_written())
    config = _remember_agent()
    config["spec"]["permissions"] = {"denied_actions": ["remember"]}
    runtime = await _runtime(tmp_path, config)
    agente = runtime._agents[AGENT]
    seen = await _run_capturing_tools(agente)
    assert REMEMBER_TOOL_NAME not in _names(seen)
    # Not offered, so it is not even prepared: no GET /types for the tool's sake.
    types_for_tool = types.call_count
    out = await seen["tool_fn"]("remember", {"type": "preferencia-cliente", "content": "x"})
    assert out == {"error": "tool 'remember' no permitida por permissions"}
    assert write.call_count == 0
    assert types.call_count == types_for_tool


@pytest.mark.respx(assert_all_called=False)
async def test_tool_fn_gives_remember_the_session_and_subject(tmp_path, respx_mock):
    respx_mock.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
    respx_mock.post(f"{BASE}/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "rules": [],
                "facts": [],
                "knowledge": [],
                "preferences": [],
                "episodes": [],
                "trace_id": "t",
            },
        )
    )
    write = respx_mock.post(f"{BASE}/write").mock(return_value=_written())
    runtime = await _runtime(tmp_path, _remember_agent())
    agente = runtime._agents[AGENT]
    seen = await _run_capturing_tools(agente, context={"user_id": "u-1"})
    out = await seen["tool_fn"](
        "remember", {"type": "preferencia-cliente", "content": "x", "key": "k"}
    )
    assert out == {"result": "stored (active)"}
    (body,) = _bodies(write)
    assert body["session"] == "s1"
    assert body["subject"] == agente._memory.shared.subject_for({"user_id": "u-1"})
    assert body["subject"] is not None


async def test_agent_without_shared_gets_no_shared_keys_in_the_tool_context(tmp_path):
    runtime = await _runtime(tmp_path, _agente())
    agente = runtime._agents[AGENT]
    contexts = []

    async def spy(name, args, context=None):
        contexts.append(context)
        return {"ok": True}

    agente._tools.execute = spy
    seen = await _run_capturing_tools(agente)
    await seen["tool_fn"]("cualquiera", {})
    assert contexts
    assert "memory_session" not in contexts[0]
    assert "shared_subject" not in contexts[0]


async def test_remember_never_logs_content_or_key(caplog):
    shared = _shared()
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(*TYPES))
        m.post(f"{BASE}/write").mock(return_value=_written())
        with caplog.at_level(logging.DEBUG):
            await _call(
                shared,
                {"type": "preferencia-cliente", "content": "CONTENIDO-SECRETO", "key": "CLAVE-X"},
            )
            m.post(f"{BASE}/write").mock(return_value=_error(503, "memory.unavailable"))
            await _call(
                shared,
                {"type": "preferencia-cliente", "content": "CONTENIDO-SECRETO", "key": "CLAVE-X"},
            )
    assert "CONTENIDO-SECRETO" not in caplog.text
    assert "CLAVE-X" not in caplog.text


async def test_review_type_without_session_no_request():
    """Like the edge: a type with approval `review` needs a session (GET /types says which)."""
    reviewed = MemoryTypeInfo(**{**LEARN.__dict__, "name": "nota", "approval": "review"})
    auto = MemoryTypeInfo(**{**LEARN.__dict__, "name": "dato", "approval": "auto"})
    shared = _shared()
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=_types_response(reviewed, auto))
        write = m.post(f"{BASE}/write").mock(return_value=_written())
        out = await _call(shared, {"type": "nota", "content": {"a": 1}}, {"shared_subject": "x"})
        assert out["error"].startswith("memory.invalid_content: ")
        assert "session" in out["error"]
        assert write.call_count == 0

        # An auto type with agent scope needs none; the reviewed one goes with a session.
        out = await _call(shared, {"type": "dato", "content": {"a": 1}}, {})
        assert out == {"result": "stored (active)"}
        out = await _call(shared, {"type": "nota", "content": {"a": 1}}, {"memory_session": "s1"})
        assert out == {"result": "stored (active)"}
    assert write.call_count == 2
