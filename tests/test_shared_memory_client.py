import json
import re

import httpx
import pytest
import respx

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
from astromesh.memory.shared.shockfront import (
    GROUPS,
    ShockfrontMemoryClient,
    session_wire,
    subject_wire,
)

BASE = "https://edge.test/memory/v1"
KEY = "sf_live_test"


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", KEY)


def _client() -> ShockfrontMemoryClient:
    return ShockfrontMemoryClient(endpoint=BASE)


def err(code, status, **extra):
    return httpx.Response(
        status,
        json={"error": {"type": "shockfront_error", "code": code, "message": "nope", **extra}},
    )


def _row(name, **kw):
    row = {
        "name": name,
        "format": "text",
        "scope": "subject",
        "approval": "auto",
        "mode": "append",
        "read": True,
        "write": True,
        "delete": False,
        "origin": "agent",
        "class": "fact",
    }
    row.update(kw)
    return row


def _item(id_, cls="fact", score=0.5, **kw):
    item = {
        "id": id_,
        "type": "t",
        "class": cls,
        "version": 1,
        "status": "active",
        "content": "hola",
        "score": score,
        "confidence": 0.6,
        "source": "agent",
        "confirmations": 0,
        "created_at": "2026-12-07T00:00:00Z",
    }
    item.update(kw)
    return item


def _grouped(**groups):
    body = {g: [] for g in GROUPS}
    body.update(groups)
    body["trace_id"] = "t1"
    return body


@respx.mock
async def test_types_parsed_and_header():
    route = respx.get(f"{BASE}/types").respond(
        200,
        json={
            "types": [
                _row("aprendizaje-soporte", format="json", schema={"type": "object"}),
                _row("preferencia-cliente", max_chars=2000, mode="upsert"),
            ]
        },
    )
    c = _client()
    types = await c.list_types()
    await c.aclose()
    req = route.calls.last.request
    assert req.headers["x-shockfront-key"] == KEY
    assert "authorization" not in req.headers
    assert [t.name for t in types] == ["aprendizaje-soporte", "preferencia-cliente"]
    assert types[1].max_chars == 2000
    assert types[0].schema == {"type": "object"}
    assert types[1].mode == "upsert"
    assert not hasattr(types[0], "origin")


@respx.mock
async def test_write_and_search_bodies():
    w = respx.post(f"{BASE}/write").respond(
        200, json={"id": "mem_1", "version": 2, "status": "active", "findings": ["pii"], "x": 1}
    )
    s = respx.post(f"{BASE}/search").respond(200, json=_grouped(facts=[_item("mem_1")]))
    c = _client()
    res = await c.write(type="t", content="prefiere email", key="canal", subject="s1:ab")
    assert set(json.loads(w.calls.last.request.content)) == {"type", "content", "key", "subject"}
    assert (res.id, res.version, res.status, res.findings) == ("mem_1", 2, "active", ("pii",))
    sr = await c.search(query="hola", types=["t"], session="s1", subject="h1:x", top_k=3)
    assert set(json.loads(s.calls.last.request.content)) == {
        "query",
        "types",
        "session",
        "subject",
        "top_k",
    }
    assert sr.trace_id == "t1"
    assert sr.items[0].id == "mem_1"
    await c.aclose()
    await c.aclose()  # idempotent


@pytest.mark.parametrize(
    ("status", "code", "cls"),
    [
        (404, "memory.unknown_type", SharedMemoryUnknownTypeError),
        (403, "memory.not_granted", SharedMemoryNotGrantedError),
        (400, "memory.invalid_content", SharedMemoryInvalidContentError),
        (422, "memory.rejected", SharedMemoryRejectedError),
        (429, "memory.quota_exceeded", SharedMemoryQuotaError),
        (404, "memory.not_found", SharedMemoryNotFoundError),
        (503, "memory.unavailable", SharedMemoryUnavailableError),
        (401, "edge.unauthorized", SharedMemoryAuthError),
    ],
)
@respx.mock
async def test_every_m3_code_maps_to_its_class(status, code, cls):
    extra = {"rule": "detector.injection"} if code == "memory.rejected" else {}
    respx.post(f"{BASE}/write").mock(return_value=err(code, status, **extra))
    c = _client()
    with pytest.raises(cls) as ei:
        await c.write(type="t", content="x")
    await c.aclose()
    exc = ei.value
    assert exc.code == code
    assert exc.status == status
    assert KEY not in str(exc)
    if extra:
        assert exc.rule == "detector.injection"


@respx.mock
async def test_garbage_timeout_transport_are_unavailable():
    c = _client()
    route = respx.post(f"{BASE}/write")
    route.respond(502, html="<html>bad gateway</html>")
    with pytest.raises(SharedMemoryUnavailableError) as ei:
        await c.write(type="t", content="x")
    assert ei.value.reason == "memory.unavailable"

    respx.post(f"{BASE}/search").respond(200, json={"items": "nope", "trace_id": "t"})
    with pytest.raises(SharedMemoryUnavailableError) as ei:
        await c.search(query="q", types=["t"])
    assert ei.value.reason == "memory.bad_response"

    route.mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(SharedMemoryUnavailableError) as ei:
        await c.write(type="t", content="x")
    assert ei.value.reason == "memory.timeout"

    route.mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(SharedMemoryUnavailableError) as ei:
        await c.write(type="t", content="x")
    assert ei.value.reason == "memory.transport"

    route.mock(side_effect=None, return_value=err("edge.bad_request", 413))
    with pytest.raises(SharedMemoryError) as ei:
        await c.write(type="t", content="x")
    assert type(ei.value) is SharedMemoryError
    assert ei.value.code == "edge.bad_request"
    assert ei.value.status == 413

    route.mock(return_value=httpx.Response(418, json={"x": 1}))
    with pytest.raises(SharedMemoryError) as ei:
        await c.write(type="t", content="x")
    assert ei.value.code == "memory.http_418"
    await c.aclose()


@pytest.mark.parametrize(
    "failure",
    [httpx.DecodingError("garbled"), httpx.TooManyRedirects("loop")],
    ids=["decoding", "redirects"],
)
@respx.mock
async def test_any_other_httpx_error_is_unavailable(failure):
    c = _client()
    respx.post(f"{BASE}/search").mock(side_effect=failure)
    with pytest.raises(SharedMemoryUnavailableError) as ei:
        await c.search(query="q", types=["t"])
    assert ei.value.reason == "memory.bad_response"
    assert ei.value.__cause__ is failure
    assert KEY not in str(ei.value)
    await c.aclose()


@respx.mock
async def test_missing_key_raises_before_request(monkeypatch):
    monkeypatch.delenv("SHOCKFRONT_KEY", raising=False)
    c = ShockfrontMemoryClient(endpoint=BASE, timeout=3)
    with pytest.raises(SharedMemoryAuthError) as ei:
        await c.list_types()
    assert ei.value.code == "memory.missing_api_key"
    assert "SHOCKFRONT_KEY" in str(ei.value)
    assert ei.value.status is None
    assert c._get_client().timeout == httpx.Timeout(3.0)
    assert c.endpoint == BASE
    await c.aclose()


def test_subject_wire_vectors():
    assert subject_wire("user-42", agent_name="soporte", hmac_key="k-test") == (
        "h1:80eaa19c349323d8cff54c7b6051af9d57489e250ec10c70143a6d242b69f1ab"
    )
    assert subject_wire("user-42", agent_name="soporte", hmac_key=None) == (
        "s1:dc30afa6a5f751adf3a4ba50f8277900553162cc3070de03222faecf902acbe2"
    )
    assert subject_wire("user-42", agent_name="otro", hmac_key=None) != subject_wire(
        "user-42", agent_name="soporte", hmac_key=None
    )


def test_session_wire():
    assert session_wire("s1::agente-b") == "s1::agente-b"
    assert session_wire("whatsapp:+5491155550000") == (
        "x1:5feff2c0238d9be7bb90762e914b6344d7c0f29793522b8e426343e5c82487f9"
    )
    assert session_wire("a" * 129).startswith("x1:")
    assert session_wire("con espacio").startswith("x1:")
    assert session_wire("") is None
    assert session_wire(None) is None
    assert all(
        re.fullmatch(r"[A-Za-z0-9:._-]{1,128}", session_wire(s))
        for s in ["whatsapp:+54", "a" * 500, "ñandú"]
    )


@respx.mock
async def test_search_grouped_and_strict():
    route = respx.post(f"{BASE}/search")
    route.respond(
        200,
        json=_grouped(
            rules=[_item("r1", "rule", None)],
            facts=[_item("f1")],
            preferences=[_item("p1", "preference", 0.4)],
            episodes=[_item("e1", "episode", None), _item("e2", "episode", None)],
        ),
    )
    c = _client()
    res = await c.search(query="q", types=["t"])
    assert res.rules[0].item_class == "rule"
    assert res.rules[0].score is None
    assert res.facts[0].confidence == 0.6
    assert res.facts[0].source == "agent"
    assert res.facts[0].confirmations == 0
    assert [i.id for i in res.episodes] == ["e1", "e2"]
    assert [i.id for i in res.items] == ["r1", "f1", "p1", "e1", "e2"]
    assert res.knowledge == ()
    assert res.trace_id == "t1"

    good = _grouped(facts=[_item("f1")])
    no_conf = _item("f1")
    del no_conf["confidence"]
    no_class = _item("f1")
    del no_class["class"]
    missing_group = {k: v for k, v in good.items() if k != "knowledge"}
    bad_bodies = [
        {"items": [], "trace_id": "t"},
        missing_group,
        {**good, "facts": "nope"},
        _grouped(facts=[no_conf]),
        _grouped(facts=[no_class]),
        _grouped(facts=["not-a-dict"]),
        _grouped(facts=[_item("f1", version="1")]),
        _grouped(facts=[_item("f1", confirmations=True)]),
        _grouped(facts=[_item("f1", confidence="0.6")]),
        _grouped(facts=[_item("f1", score="high")]),
        _grouped(facts=[_item("f1", source=3)]),
    ]
    for bad in bad_bodies:
        route.respond(200, json=bad)
        with pytest.raises(SharedMemoryUnavailableError) as ei:
            await c.search(query="q", types=["t"])
        assert ei.value.reason == "memory.bad_response"
    await c.aclose()


@respx.mock
async def test_write_reinforced_and_conflict():
    route = respx.post(f"{BASE}/write")
    c = _client()
    route.respond(200, json={"id": "d1", "version": 3, "status": "reinforced", "findings": []})
    res = await c.write(type="t", content="x")
    assert res.status == "reinforced"
    assert res.conflicts_with is None
    assert (res.id, res.version) == ("d1", 3)

    route.respond(
        200,
        json={
            "id": "d1",
            "version": 3,
            "status": "quarantined",
            "findings": [],
            "conflicts_with": {"id": "d0", "version": 2},
        },
    )
    res = await c.write(type="t", content="x")
    assert res.conflicts_with == {"id": "d0", "version": 2}

    route.respond(200, json={"id": "d1", "version": 3, "status": "nuevo-estado", "findings": []})
    res = await c.write(type="t", content="x")
    assert res.status == "nuevo-estado"
    await c.aclose()


@respx.mock
async def test_types_class_required_and_rules_only_search():
    respx.get(f"{BASE}/types").respond(200, json={"types": [_row("p", **{"class": "preference"})]})
    c = _client()
    assert (await c.list_types())[0].type_class == "preference"

    row = _row("p")
    del row["class"]
    respx.get(f"{BASE}/types").respond(200, json={"types": [row]})
    with pytest.raises(SharedMemoryUnavailableError) as ei:
        await c.list_types()
    assert ei.value.reason == "memory.bad_response"

    s = respx.post(f"{BASE}/search").respond(200, json=_grouped())
    res = await c.search(query="hola", types=[])
    assert json.loads(s.calls.last.request.content) == {"query": "hola", "types": []}
    assert res.items == ()
    await c.search(types=[])
    assert json.loads(s.calls.last.request.content) == {"types": []}
    await c.aclose()


@respx.mock
async def test_write_bad_conflicts_with_is_bad_response():
    route = respx.post(f"{BASE}/write")
    c = _client()
    for bad in ({"version": 2}, {"id": "d0", "version": "2"}, "d0"):
        route.respond(
            200,
            json={
                "id": "d1",
                "version": 3,
                "status": "quarantined",
                "findings": [],
                "conflicts_with": bad,
            },
        )
        with pytest.raises(SharedMemoryUnavailableError) as ei:
            await c.write(type="t", content="x")
        assert ei.value.reason == "memory.bad_response"
    await c.aclose()


@respx.mock
@pytest.mark.parametrize("content", [42, 3.5, True, False, None, "", {"a": [1]}, [1, "x"]])
async def test_search_accepts_any_json_content(content):
    """One stored item with a number, a bool or null must not break every read."""
    respx.post(f"{BASE}/search").respond(
        200, json=_grouped(facts=[_item("f1", content=content), _item("f2")])
    )
    c = _client()
    res = await c.search(query="q", types=["t"])
    assert [i.content for i in res.facts] == [content, "hola"]
    await c.aclose()
