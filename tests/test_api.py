import pytest


async def test_health(client):
    resp = await client.get("/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "version" in data


async def test_list_agents_includes_bundled_config(client):
    resp = await client.get("/v1/agents")
    assert resp.status_code == 200
    agents = resp.json()["agents"]
    assert isinstance(agents, list)
    assert len(agents) >= 1


async def test_get_agent_not_found(client):
    resp = await client.get("/v1/agents/nonexistent")
    assert resp.status_code == 404


async def test_get_agent_returns_full_config(client):
    resp = await client.get("/v1/agents")
    assert resp.status_code == 200
    agents = resp.json()["agents"]
    assert len(agents) >= 1
    name = agents[0]["name"]
    detail = await client.get(f"/v1/agents/{name}")
    assert detail.status_code == 200
    body = detail.json()
    assert body.get("kind") == "Agent"
    assert "metadata" in body
    assert "spec" in body
    assert "identity" in body["spec"]
    assert "display_name" in body["spec"]["identity"]


async def test_run_agent_unknown_returns_404(client):
    resp = await client.post(
        "/v1/agents/definitely-nonexistent-agent/run",
        json={"query": "hello"},
    )
    assert resp.status_code == 404


async def test_run_agent_model_provider_error_returns_502(client, monkeypatch):
    from astromesh.api.routes import agents as agents_module
    from astromesh.errors import ModelProviderError

    class FakeRuntime:
        async def run(self, *_args, **_kwargs):
            raise ModelProviderError(
                "Could not resolve the LLM server hostname (DNS lookup failed).",
                hint="Use http://127.0.0.1:11434 when the API runs on the host.",
                code="model_dns_resolution_failed",
            )

    monkeypatch.setattr(agents_module, "_runtime", FakeRuntime())
    resp = await client.post("/v1/agents/any-agent/run", json={"query": "hello"})
    assert resp.status_code == 502
    detail = resp.json()["detail"]
    assert detail["error"] == "model_dns_resolution_failed"
    assert "DNS" in detail["message"]
    assert detail["hint"]
    assert detail["rule"] is None


async def _run_blocked(client, monkeypatch, **kwargs):
    from astromesh.api.routes import agents as agents_module
    from astromesh.errors import ProviderBlockedError

    class FakeRuntime:
        async def run(self, *_args, **_kwargs):
            raise ProviderBlockedError("Shockfront blocked ...", **kwargs)

    monkeypatch.setattr(agents_module, "_runtime", FakeRuntime())
    return await client.post("/v1/agents/any-agent/run", json={"query": "hello"})


async def test_run_agent_blocked_returns_403_with_rule(client, monkeypatch):
    resp = await _run_blocked(client, monkeypatch, rule="pii.input", hint="h")
    assert resp.status_code == 403
    assert resp.json()["detail"] == {
        "error": "model_provider_blocked",
        "message": "Shockfront blocked ...",
        "hint": "h",
        "rule": "pii.input",
    }


async def test_run_agent_shared_memory_unavailable_returns_503(client, monkeypatch):
    from astromesh.api.routes import agents as agents_module
    from astromesh.errors import SharedMemoryUnavailableError

    class FakeRuntime:
        async def run(self, *_args, **_kwargs):
            raise SharedMemoryUnavailableError(
                "Shockfront shared memory unavailable …",
                code="shared_memory_unavailable",
                reason="memory.unavailable",
            )

    monkeypatch.setattr(agents_module, "_runtime", FakeRuntime())
    resp = await client.post("/v1/agents/any-agent/run", json={"query": "hola"})
    assert resp.status_code == 503
    assert resp.json()["detail"] == {
        "error": "shared_memory_unavailable",
        "message": "Shockfront shared memory unavailable …",
        "reason": "memory.unavailable",
    }


async def test_run_agent_blocked_by_stream_cut_has_null_rule(client, monkeypatch):
    resp = await _run_blocked(client, monkeypatch, rule=None)
    assert resp.status_code == 403
    assert resp.json()["detail"]["rule"] is None


async def test_create_agent_minimal_returns_201(client):
    resp = await client.post("/v1/agents", json={"metadata": {"name": "api-test-draft-agent"}})
    assert resp.status_code == 201


async def test_delete_unknown_agent_returns_404(client):
    resp = await client.delete("/v1/agents/unknown-agent-that-does-not-exist")
    assert resp.status_code == 404


async def test_list_tools(client):
    """Hasta 0.36.0 devolvía `[]` fijo; ahora reporta builtins e integraciones."""
    resp = await client.get("/v1/tools")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == len(body["tools"])
    types = {t["type"] for t in body["tools"]}
    assert {"builtin", "integration"} <= types


async def test_rag_query_unknown_pipeline(client):
    resp = await client.post(
        "/v1/rag/query", json={"pipeline": "unknown-pipeline", "query": "test"}
    )
    assert resp.status_code == 404


async def test_memory_history(client):
    resp = await client.get("/v1/memory/test-agent/history/session1")
    assert resp.status_code == 200
    assert resp.json()["history"] == []


async def test_clear_memory_unknown_agent_returns_404(client):
    resp = await client.delete("/v1/memory/unknown-agent-xyz/history/test-session")
    assert resp.status_code == 404


def test_run_response_usage_schema():
    from astromesh.api.routes.agents import AgentRunResponse, UsageInfo

    usage = UsageInfo(tokens_in=10, tokens_out=20, model="gpt-4o")
    resp = AgentRunResponse(answer="hello", steps=[], usage=usage)
    assert resp.usage.tokens_in == 10
    assert resp.usage.tokens_out == 20
    assert resp.usage.model == "gpt-4o"


def test_run_response_usage_defaults_to_none():
    from astromesh.api.routes.agents import AgentRunResponse

    resp = AgentRunResponse(answer="hello")
    assert resp.usage is None
    assert resp.steps == []


_BYOK = {"X-Astromesh-Provider-Name": "openai", "X-Astromesh-Provider-Key": "sk-byok-secreto"}


def _byok_runtime(monkeypatch, *, shockfront):
    from astromesh.api.routes import agents as agents_module

    class FakeRuntime:
        def __init__(self):
            self.calls = []

        def uses_shockfront(self, name):
            return shockfront

        async def run(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return {"answer": "ok", "steps": []}

    rt = FakeRuntime()
    monkeypatch.setattr(agents_module, "_runtime", rt)
    return rt


async def test_byok_override_refused_for_a_shockfront_agent(client, monkeypatch):
    rt = _byok_runtime(monkeypatch, shockfront=True)
    resp = await client.post("/v1/agents/sf-agent/run", json={"query": "hola"}, headers=_BYOK)
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"] == "provider_override_not_allowed"
    assert "managed by Shockfront" in detail["message"]
    assert "sk-byok-secreto" not in resp.text
    assert rt.calls == [], "the agent must not run"


async def test_byok_override_still_accepted_for_a_direct_agent(client, monkeypatch):
    rt = _byok_runtime(monkeypatch, shockfront=False)
    resp = await client.post("/v1/agents/direct/run", json={"query": "hola"}, headers=_BYOK)
    assert resp.status_code == 200
    ((args, _kwargs),) = rt.calls
    assert args[3]["_provider_override"] == {"name": "openai", "key": "sk-byok-secreto"}


async def test_shockfront_agent_without_override_headers_runs(client, monkeypatch):
    rt = _byok_runtime(monkeypatch, shockfront=True)
    resp = await client.post("/v1/agents/sf-agent/run", json={"query": "hola"})
    assert resp.status_code == 200
    assert len(rt.calls) == 1


@pytest.mark.parametrize("shockfront", [True, False])
async def test_body_provider_override_never_reaches_the_run(client, monkeypatch, shockfront):
    rt = _byok_runtime(monkeypatch, shockfront=shockfront)
    body = {
        "query": "hola",
        "context": {
            "_provider_override": {"name": "openai", "key": "sk-body"},
            "_handoffs": ["x"],
            "_nexus_run_token": "tok",
            "locale": "es-AR",
        },
    }
    resp = await client.post("/v1/agents/any/run", json=body)
    assert resp.status_code == 200
    ((args, _kwargs),) = rt.calls
    # Reserved keys are dropped; the Nexus run token (minted by Nexus) and caller keys pass.
    assert args[3] == {"_nexus_run_token": "tok", "locale": "es-AR"}


async def test_runtime_refusal_maps_to_400(client, monkeypatch):
    from astromesh.api.routes import agents as agents_module
    from astromesh.errors import ProviderOverrideNotAllowed

    class FakeRuntime:
        def uses_shockfront(self, name):
            return False

        async def run(self, *_a, **_k):
            raise ProviderOverrideNotAllowed("sf-agent")

    monkeypatch.setattr(agents_module, "_runtime", FakeRuntime())
    resp = await client.post("/v1/agents/sf-agent/run", json={"query": "hola"}, headers=_BYOK)
    assert resp.status_code == 400
    assert resp.json()["detail"]["error"] == "provider_override_not_allowed"


async def test_byok_check_fails_closed_without_uses_shockfront(client, monkeypatch):
    from astromesh.api.routes import agents as agents_module

    ran = []

    class OldRuntime:
        async def run(self, *a, **k):
            ran.append(1)
            return {"answer": "ok", "steps": []}

    monkeypatch.setattr(agents_module, "_runtime", OldRuntime())
    resp = await client.post("/v1/agents/x/run", json={"query": "hola"}, headers=_BYOK)
    assert resp.status_code == 400
    assert ran == []
