import json
import logging

import httpx
import pytest
import respx

from astromesh.core.memory import MemoryManager
from astromesh.errors import SharedMemoryUnavailableError
from astromesh.memory.factory import build_shared_memory
from astromesh.memory.shared.config import SharedMemoryConfig, SharedReadEntry
from astromesh.memory.shared.service import (
    UNAVAILABLE_COOLDOWN_S,
    SharedMemory,
    empty_shared,
)
from astromesh.memory.shared.shockfront import ShockfrontMemoryClient, subject_wire

BASE = "https://edge.test/memory/v1"
GROUP_KEYS = {"rules", "facts", "knowledge", "preferences", "episodes"}
ITEM_KEYS = {"type", "content", "version", "status", "confidence", "source"}


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", "sf_live_test")


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _shared(
    read=(("b-tipo", 2), ("a-tipo", 5)),
    on_unavailable="open",
    clock=None,
    subject_from=None,
    subject_hmac_key_env=None,
    agent="soporte",
):
    cfg = SharedMemoryConfig(
        source="shockfront",
        endpoint=BASE,
        api_key_env="SHOCKFRONT_KEY",
        subject_from=subject_from,
        subject_hmac_key_env=subject_hmac_key_env,
        read=tuple(SharedReadEntry(type=t, top_k=k) for t, k in read),
        remember_tool=False,
        on_unavailable=on_unavailable,
        timeout=5.0,
    )
    kw = {"clock": clock} if clock is not None else {}
    return SharedMemory(agent, cfg, ShockfrontMemoryClient(endpoint=BASE), **kw)


def _item(id_, cls="fact", type_="t", content="hola"):
    return {
        "id": id_,
        "type": type_,
        "class": cls,
        "version": 1,
        "status": "active",
        "content": content,
        "score": 0.5,
        "confidence": 0.6,
        "source": "agent",
        "confirmations": 0,
        "created_at": "2026-12-07T00:00:00Z",
    }


def _grouped(**groups):
    body = {g: [] for g in GROUP_KEYS}
    body.update(groups)
    body["trace_id"] = "tr1"
    return httpx.Response(200, json=body)


def _err(code, status):
    return httpx.Response(
        status, json={"error": {"type": "shockfront_error", "code": code, "message": "nope"}}
    )


def _type_row(name, cls="fact", read=True, write=True):
    return {
        "name": name,
        "format": "text",
        "scope": "subject",
        "approval": "auto",
        "mode": "append",
        "read": read,
        "write": write,
        "delete": False,
        "origin": "agent",
        "class": cls,
    }


def _bodies(route):
    return [json.loads(c.request.content) for c in route.calls]


async def test_reads_each_entry_in_yaml_order():
    sm = _shared()
    with respx.mock(assert_all_called=False) as m:
        search = m.post(f"{BASE}/search").mock(
            side_effect=[
                _grouped(facts=[_item("b1", type_="b-tipo", content="de b")]),
                _grouped(
                    facts=[_item("a1", type_="a-tipo"), _item("a2", type_="a-tipo")],
                    preferences=[_item("p1", cls="preference", type_="a-tipo")],
                ),
            ]
        )
        result = await sm.read(query="hola", session="whatsapp:+5491155550000", subject=None)
    bodies = _bodies(search)
    assert [b["types"] for b in bodies] == [["b-tipo"], ["a-tipo"]]
    assert [b["top_k"] for b in bodies] == [2, 5]
    assert all(b["session"].startswith("x1:5feff2c0") for b in bodies)
    assert set(result) == GROUP_KEYS
    assert result["facts"][0]["content"] == "de b"
    assert [i["type"] for i in result["facts"]] == ["b-tipo", "a-tipo", "a-tipo"]
    assert len(result["preferences"]) == 1
    for group in result.values():
        for item in group:
            assert set(item) == ITEM_KEYS
    assert result["facts"][0] == {
        "type": "b-tipo",
        "content": "de b",
        "version": 1,
        "status": "active",
        "confidence": 0.6,
        "source": "agent",
    }


async def test_rules_deduplicated_across_entries():
    sm = _shared()
    rules = [_item("r1", cls="rule", content="uno"), _item("r2", cls="rule", content="dos")]
    with respx.mock() as m:
        m.post(f"{BASE}/search").mock(
            side_effect=[
                _grouped(rules=rules, facts=[_item("f1")]),
                _grouped(rules=rules, facts=[_item("f1"), _item("f2")]),
            ]
        )
        result = await sm.read(query="hola", session="s1", subject=None)
    assert [i["content"] for i in result["rules"]] == ["uno", "dos"]
    assert len(result["facts"]) == 2


async def test_empty_read_searches_rules_only_when_a_rule_type_is_readable():
    sm = _shared(read=())
    rows = {"types": [_type_row("reglas", cls="rule"), _type_row("hechos")]}
    with respx.mock() as m:
        m.get(f"{BASE}/types").mock(return_value=httpx.Response(200, json=rows))
        search = m.post(f"{BASE}/search").mock(
            return_value=_grouped(rules=[_item("r1", cls="rule", content="uno")])
        )
        for q in ("hola", "", "  "):
            result = await sm.read(query=q, session="s1", subject=None)
            assert [i["content"] for i in result["rules"]] == ["uno"]
    for body in _bodies(search):
        assert body["types"] == []
        assert "query" not in body
    assert search.call_count == 3


async def test_empty_read_without_a_readable_rule_type_makes_no_search():
    sm = _shared(read=())
    rows = {
        "types": [
            _type_row("hechos"),
            _type_row("prefs", cls="preference"),
            _type_row("reglas-w", cls="rule", read=False),
        ]
    }
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{BASE}/types").mock(return_value=httpx.Response(200, json=rows))
        search = m.post(f"{BASE}/search").mock(return_value=_grouped())
        result = await sm.read(query="hola", session="s1", subject=None)
    assert result == empty_shared()
    assert search.call_count == 0


async def test_empty_read_types_failure_follows_on_unavailable(caplog):
    with respx.mock() as m:
        m.get(f"{BASE}/types").mock(return_value=_err("memory.unavailable", 503))
        open_sm = _shared(read=())
        with caplog.at_level(logging.WARNING):
            assert await open_sm.read(query="hola", session="s1", subject=None) == empty_shared()
        assert "soporte" in caplog.text
        closed_sm = _shared(read=(), on_unavailable="closed")
        with pytest.raises(SharedMemoryUnavailableError) as ei:
            await closed_sm.read(query="hola", session="s1", subject=None)
    assert ei.value.reason == "memory.unavailable"


async def test_empty_groups_stay_empty_lists():
    sm = _shared(read=(("b-tipo", 2),))
    with respx.mock() as m:
        m.post(f"{BASE}/search").mock(return_value=_grouped())
        first = await sm.read(query="hola", session="s1", subject=None)
        assert first == {
            "rules": [],
            "facts": [],
            "knowledge": [],
            "preferences": [],
            "episodes": [],
        }
        first["facts"].append({"x": 1})
        second = await sm.read(query="hola", session="s1", subject=None)
    assert second["facts"] == []
    assert empty_shared() is not empty_shared()
    assert empty_shared()["rules"] is not empty_shared()["rules"]


async def test_subject_missing_sends_no_subject():
    sm = _shared(subject_from="user_id", read=(("b-tipo", 2),))
    for ctx in (
        None,
        {},
        {"user_id": ""},
        {"user_id": "   "},
        {"user_id": {"x": 1}},
        {"user_id": True},
        {"otro": "u-1"},
    ):
        assert sm.subject_for(ctx) is None
    with respx.mock() as m:
        search = m.post(f"{BASE}/search").mock(return_value=_grouped())
        await sm.read(query="hola", session="s1", subject=None)
    assert "subject" not in _bodies(search)[0]

    assert (
        sm.subject_for({"user_id": 42})
        == sm.subject_for({"user_id": " 42 "})
        == subject_wire("42", agent_name="soporte", hmac_key=None)
    )


async def test_subject_is_sent_when_given():
    sm = _shared(read=(("b-tipo", 2),))
    with respx.mock() as m:
        search = m.post(f"{BASE}/search").mock(return_value=_grouped())
        await sm.read(query="hola", session="s1", subject="s1:ab")
    assert _bodies(search)[0]["subject"] == "s1:ab"


def test_hmac_env_declared_but_empty_never_falls_back_to_s1(monkeypatch, caplog):
    monkeypatch.delenv("SF_SUBJ", raising=False)
    sm = _shared(subject_from="user_id", subject_hmac_key_env="SF_SUBJ")
    with caplog.at_level(logging.ERROR):
        assert sm.subject_for({"user_id": "u-1"}) is None
        assert sm.subject_for({"user_id": "u-2"}) is None
    assert caplog.text.count("SF_SUBJ") == 1
    monkeypatch.setenv("SF_SUBJ", "k-test")
    assert sm.subject_for({"user_id": "user-42"}).startswith("h1:80eaa19c")


async def test_long_query_truncated_empty_query_skipped():
    sm = _shared(read=(("b-tipo", 2),))
    with respx.mock() as m:
        search = m.post(f"{BASE}/search").mock(return_value=_grouped())
        await sm.read(query="x" * 5000, session="s1", subject=None)
        assert len(_bodies(search)[0]["query"]) == 4000
        calls = search.call_count
        for q in ("", "  "):
            assert await sm.read(query=q, session="s1", subject=None) == empty_shared()
        assert search.call_count == calls


async def test_open_cooldown_after_unavailable(caplog):
    clock = Clock()
    sm = _shared(read=(("b-tipo", 2),), clock=clock)
    with respx.mock() as m:
        search = m.post(f"{BASE}/search").mock(side_effect=httpx.ReadTimeout("slow"))
        with caplog.at_level(logging.WARNING):
            assert await sm.read(query="hola de usuario", session="s1", subject=None) == (
                empty_shared()
            )
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "soporte" in warnings[0].getMessage()
        assert "memory.timeout" in warnings[0].getMessage()
        assert "hola de usuario" not in caplog.text
        assert "sf_live_test" not in caplog.text
        assert search.call_count == 1

        clock.t = 10.0
        assert await sm.read(query="hola", session="s1", subject=None) == empty_shared()
        assert search.call_count == 1

        clock.t = UNAVAILABLE_COOLDOWN_S + 1
        await sm.read(query="hola", session="s1", subject=None)
        assert search.call_count == 2


async def test_not_granted_warns_naming_types_and_has_no_cooldown(caplog):
    clock = Clock()
    sm = _shared(read=(("b-tipo", 2),), clock=clock)
    with respx.mock() as m:
        search = m.post(f"{BASE}/search").mock(return_value=_err("memory.not_granted", 403))
        with caplog.at_level(logging.WARNING):
            assert await sm.read(query="hola", session="s1", subject=None) == empty_shared()
        assert "memory.not_granted" in caplog.text
        assert "b-tipo" in caplog.text
        await sm.read(query="hola", session="s1", subject=None)
    assert search.call_count == 2


async def test_unreadable_warning_names_only_not_granted_or_unknown_entries(caplog):
    # The first failure is a 503: the old code only looked at that one and either warned about
    # every failed type or (as here) about none. Only the entries whose own code is
    # not_granted / unknown_type are named.
    def by_type(request):
        t = json.loads(request.content)["types"][0]
        if t == "caido":
            return _err("memory.unavailable", 503)
        if t == "vedado":
            return _err("memory.not_granted", 403)
        if t == "inexistente":
            return _err("memory.unknown_type", 404)
        return _grouped()

    sm = _shared(read=(("caido", 2), ("vedado", 2), ("inexistente", 2), ("sano", 2)))
    with respx.mock() as m:
        m.post(f"{BASE}/search").mock(side_effect=by_type)
        with caplog.at_level(logging.WARNING):
            assert await sm.read(query="hola", session="s1", subject=None) == empty_shared()
    unreadable = [r.getMessage() for r in caplog.records if "not readable" in r.getMessage()]
    assert len(unreadable) == 1
    assert "vedado" in unreadable[0]
    assert "inexistente" in unreadable[0]
    assert "caido" not in unreadable[0]
    assert "sano" not in unreadable[0]


async def test_unavailable_failure_never_warns_unreadable(caplog):
    sm = _shared(read=(("caido", 2),), clock=Clock())
    with respx.mock() as m:
        m.post(f"{BASE}/search").mock(return_value=_err("memory.unavailable", 503))
        with caplog.at_level(logging.WARNING):
            await sm.read(query="hola", session="s1", subject=None)
    assert "not readable" not in caplog.text


@pytest.mark.parametrize(
    "failure",
    [httpx.DecodingError("garbled"), httpx.TooManyRedirects("loop")],
    ids=["decoding", "redirects"],
)
async def test_open_mode_survives_any_httpx_error(failure):
    sm = _shared(read=(("b-tipo", 2),))
    with respx.mock() as m:
        m.post(f"{BASE}/search").mock(side_effect=failure)
        assert await sm.read(query="hola", session="s1", subject=None) == empty_shared()


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("unavailable", "memory.unavailable"),
        ("not_granted", "memory.not_granted"),
        ("timeout", "memory.timeout"),
        ("missing_key", "memory.missing_api_key"),
    ],
)
async def test_closed_raises_unavailable(failure, reason, monkeypatch):
    sm = _shared(read=(("b-tipo", 2),), on_unavailable="closed")
    with respx.mock(assert_all_called=False) as m:
        if failure == "unavailable":
            search = m.post(f"{BASE}/search").mock(return_value=_err("memory.unavailable", 503))
        elif failure == "not_granted":
            search = m.post(f"{BASE}/search").mock(return_value=_err("memory.not_granted", 403))
        elif failure == "timeout":
            search = m.post(f"{BASE}/search").mock(side_effect=httpx.ReadTimeout("slow"))
        else:
            monkeypatch.delenv("SHOCKFRONT_KEY")
            search = m.post(f"{BASE}/search").mock(return_value=_grouped())
        with pytest.raises(SharedMemoryUnavailableError) as ei:
            await sm.read(query="hola", session="s1", subject=None)
        assert ei.value.reason == reason
        assert ei.value.code == "shared_memory_unavailable"
        assert "soporte" in str(ei.value)
        with pytest.raises(SharedMemoryUnavailableError):
            await sm.read(query="hola", session="s1", subject=None)
        # No cooldown in closed: a request is attempted each time (none for a missing key).
        assert search.call_count == (0 if failure == "missing_key" else 2)


async def test_one_failing_entry_is_all_or_nothing():
    with respx.mock() as m:
        m.post(f"{BASE}/search").mock(
            side_effect=[_grouped(facts=[_item("f1")]), _err("memory.unavailable", 503)]
        )
        open_result = await _shared().read(query="hola", session="s1", subject=None)
        assert open_result == empty_shared()
    with respx.mock() as m:
        m.post(f"{BASE}/search").mock(
            side_effect=[_grouped(facts=[_item("f1")]), _err("memory.unavailable", 503)]
        )
        with pytest.raises(SharedMemoryUnavailableError) as ei:
            await _shared(on_unavailable="closed").read(query="hola", session="s1", subject=None)
    assert ei.value.reason == "memory.unavailable"


async def test_writable_types_ttl_and_retry():
    clock = Clock()
    sm = _shared(read=(), clock=clock)
    rows = {"types": [_type_row("zeta"), _type_row("alfa"), _type_row("solo-lee", write=False)]}
    with respx.mock() as m:
        types = m.get(f"{BASE}/types").mock(return_value=httpx.Response(200, json=rows))
        assert sm.types_pending() is True
        got = await sm.writable_types()
        assert [t.name for t in got] == ["alfa", "zeta"]
        assert types.call_count == 1
        assert sm.types_pending() is False

        clock.t = 299.0
        await sm.writable_types()
        assert types.call_count == 1

        # TTL expired and the edge is down: the stale cache is served.
        clock.t = 301.0
        assert sm.types_pending() is True
        types.mock(return_value=_err("memory.unavailable", 503))
        got = await sm.writable_types()
        assert [t.name for t in got] == ["alfa", "zeta"]
        assert types.call_count == 2
        assert sm.types_pending() is False
        clock.t = 320.0
        await sm.writable_types()
        assert types.call_count == 2
        clock.t = 332.0
        assert sm.types_pending() is True


async def test_writable_types_failure_without_cache_returns_none_and_waits():
    clock = Clock()
    sm = _shared(read=(), clock=clock)
    with respx.mock() as m:
        types = m.get(f"{BASE}/types").mock(return_value=_err("memory.unavailable", 503))
        assert await sm.writable_types() is None
        assert types.call_count == 1
        assert sm.types_pending() is False
        clock.t = 10.0
        assert await sm.writable_types() is None
        assert types.call_count == 1
        clock.t = 31.0
        assert sm.types_pending() is True
        assert await sm.writable_types() is None
        assert types.call_count == 2


async def test_first_types_fetch_warns_about_unreadable_declared_types(caplog):
    sm = _shared(read=(("hechos", 2), ("secreto", 2)))
    rows = {"types": [_type_row("hechos"), _type_row("secreto", read=False)]}
    with respx.mock() as m:
        m.get(f"{BASE}/types").mock(return_value=httpx.Response(200, json=rows))
        with caplog.at_level(logging.WARNING):
            await sm.writable_types()
    assert "secreto" in caplog.text
    assert "hechos" not in caplog.text


async def test_build_context_without_shared_is_unchanged():
    mm = MemoryManager("a", {}, conversation=None)
    ctx = await mm.build_context("s1", "hola", subject="h1:x")
    assert set(ctx) == {"conversation", "semantic", "episodic"}
    assert mm.shared is None


async def test_build_context_with_shared_adds_items():
    sm = _shared(read=(("b-tipo", 2),))
    mm = MemoryManager("a", {}, conversation=None, shared=sm)
    assert mm.shared is sm
    with respx.mock() as m:
        search = m.post(f"{BASE}/search").mock(
            return_value=_grouped(facts=[_item("f1", content="dato")])
        )
        ctx = await mm.build_context("s1", "hola", subject="s1:ab")
    assert set(ctx) == {"conversation", "semantic", "episodic", "shared"}
    assert [i["content"] for i in ctx["shared"]["facts"]] == ["dato"]
    body = _bodies(search)[0]
    assert body["subject"] == "s1:ab"
    assert body["session"] == "s1"


async def test_build_context_closed_failure_propagates():
    sm = _shared(read=(("b-tipo", 2),), on_unavailable="closed")
    mm = MemoryManager("a", {}, conversation=None, shared=sm)
    with respx.mock() as m:
        m.post(f"{BASE}/search").mock(return_value=_err("memory.unavailable", 503))
        with pytest.raises(SharedMemoryUnavailableError):
            await mm.build_context("s1", "hola")


def test_build_shared_memory_factory():
    assert build_shared_memory("a", None) is None
    sm = build_shared_memory("a", {"source": "shockfront", "endpoint": BASE + "/"})
    assert isinstance(sm, SharedMemory)
    assert sm.client.endpoint == BASE
