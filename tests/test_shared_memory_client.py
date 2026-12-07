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
    }
    row.update(kw)
    return row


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
    s = respx.post(f"{BASE}/search").respond(
        200,
        json={
            "items": [
                {
                    "id": "mem_1",
                    "type": "t",
                    "version": 1,
                    "status": "active",
                    "content": "hola",
                    "score": None,
                    "created_at": "2026-12-07T00:00:00Z",
                }
            ],
            "trace_id": "mtr_1",
        },
    )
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
    assert sr.trace_id == "mtr_1"
    assert sr.items[0].score is None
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
