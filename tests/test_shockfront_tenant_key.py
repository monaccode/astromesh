"""Per-tenant Shockfront key carried on the run, not on the process."""

import asyncio

import httpx
import pytest
import respx
import yaml

from astromesh.errors import ModelProviderError
from astromesh.memory.shared.shockfront import ShockfrontMemoryClient
from astromesh.providers.openai_compat import OpenAICompatProvider
from astromesh.providers.run_key import bind_run_key, key_from_connections, reset_run_key
from astromesh.providers.shockfront import ShockfrontProvider
from astromesh.runtime.engine import AgentRuntime

BASE = "https://edge.test/managed/v1"
URL = BASE + "/chat/completions"
PROCESS_KEY = "sf_process"
TENANT_KEY = "sf_tenant"
OTHER_KEY = "sf_other"
MESSAGES = [{"role": "user", "content": "hola"}]
OK = {
    "id": "chatcmpl-1",
    "object": "chat.completion",
    "model": "gpt-4o-mini",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
}


def _shockfront(api_key: str | None = PROCESS_KEY) -> ShockfrontProvider:
    config = {"base_url": BASE, "model": "soporte-rapido"}
    if api_key is not None:
        config["api_key"] = api_key
    return ShockfrontProvider(config)


def test_key_from_connections_reads_api_key_then_key():
    assert key_from_connections({"shockfront": {"api_key": "  abc  "}}) == "abc"
    assert key_from_connections({"shockfront": {"key": "xyz"}}) == "xyz"
    assert key_from_connections({"shockfront": {"api_key": "  "}}) is None
    assert key_from_connections({"other": {"api_key": "abc"}}) is None
    assert key_from_connections(None) is None


@respx.mock
async def test_tenant_key_wins_over_the_process_key():
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    token = bind_run_key(TENANT_KEY)
    try:
        await _shockfront().complete(MESSAGES)
    finally:
        reset_run_key(token)
    sent = route.calls.last.request.headers
    assert sent["x-shockfront-key"] == TENANT_KEY
    assert sent["authorization"] == f"Bearer {TENANT_KEY}"
    assert PROCESS_KEY not in sent["x-shockfront-key"]


@respx.mock
async def test_process_key_is_used_again_after_the_run():
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    provider = _shockfront()
    token = bind_run_key(TENANT_KEY)
    try:
        await provider.complete(MESSAGES)
    finally:
        reset_run_key(token)
    await provider.complete(MESSAGES)
    assert route.calls[0].request.headers["x-shockfront-key"] == TENANT_KEY
    assert route.calls[1].request.headers["x-shockfront-key"] == PROCESS_KEY


@respx.mock
async def test_tenant_key_works_without_a_process_key(monkeypatch):
    monkeypatch.delenv("SHOCKFRONT_KEY", raising=False)
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    token = bind_run_key(TENANT_KEY)
    try:
        await _shockfront(api_key=None).complete(MESSAGES)
    finally:
        reset_run_key(token)
    assert route.calls.last.request.headers["x-shockfront-key"] == TENANT_KEY


async def test_missing_process_and_tenant_key_fails_before_the_request(monkeypatch):
    monkeypatch.delenv("SHOCKFRONT_KEY", raising=False)
    with pytest.raises(ModelProviderError) as ei:
        await _shockfront(api_key=None).complete(MESSAGES)
    assert ei.value.code == "model_missing_api_key"
    assert TENANT_KEY not in str(ei.value)


@respx.mock
async def test_concurrent_runs_keep_their_own_keys():
    seen: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["x-shockfront-key"])
        return httpx.Response(200, json=OK)

    respx.post(URL).mock(side_effect=record)
    provider = _shockfront()

    async def call(key: str) -> None:
        token = bind_run_key(key)
        try:
            await provider.complete(MESSAGES)
        finally:
            reset_run_key(token)

    await asyncio.gather(call(TENANT_KEY), call(OTHER_KEY))
    assert sorted(seen) == [OTHER_KEY, TENANT_KEY]


@respx.mock
async def test_gateway_tenant_key_does_not_replace_the_upstream_authorization():
    base = "https://gw.test/v1"
    route = respx.post(base + "/chat/completions").mock(return_value=httpx.Response(200, json=OK))
    provider = OpenAICompatProvider(
        {
            "base_url": base,
            "model": "gpt-4o-mini",
            "api_key": "upstream",
            "headers": {"X-Shockfront-Key": PROCESS_KEY},
        }
    )
    token = bind_run_key(TENANT_KEY)
    try:
        await provider.complete(MESSAGES)
    finally:
        reset_run_key(token)
    sent = route.calls.last.request.headers
    assert sent["x-shockfront-key"] == TENANT_KEY
    assert sent["authorization"] == "Bearer upstream"


@respx.mock
async def test_plain_openai_compat_does_not_send_the_tenant_key():
    base = "https://api.test/v1"
    route = respx.post(base + "/chat/completions").mock(return_value=httpx.Response(200, json=OK))
    provider = OpenAICompatProvider({"base_url": base, "model": "gpt-4o-mini", "api_key": "k"})
    token = bind_run_key(TENANT_KEY)
    try:
        await provider.complete(MESSAGES)
    finally:
        reset_run_key(token)
    assert "x-shockfront-key" not in route.calls.last.request.headers
    assert TENANT_KEY not in route.calls.last.request.headers["authorization"]


@respx.mock
async def test_memory_uses_the_tenant_key(monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", PROCESS_KEY)
    memory_base = "https://edge.test/memory/v1"
    route = respx.get(memory_base + "/types").mock(
        return_value=httpx.Response(200, json={"types": []})
    )
    client = ShockfrontMemoryClient(endpoint=memory_base, timeout=3)
    token = bind_run_key(TENANT_KEY)
    try:
        await client.list_types()
    finally:
        reset_run_key(token)
        await client.aclose()
    assert route.calls.last.request.headers["x-shockfront-key"] == TENANT_KEY


def _agent_yaml() -> str:
    return yaml.safe_dump(
        {
            "apiVersion": "astromesh/v1",
            "kind": "Agent",
            "metadata": {"name": "sf", "version": "0.1.0"},
            "spec": {
                "model": {
                    "primary": {
                        "source": "shockfront",
                        "model": "soporte-rapido",
                        "endpoint": BASE,
                    }
                },
                "prompts": {"system": "sos un agente"},
                "orchestration": {"pattern": "react", "max_iterations": 2},
            },
        }
    )


async def test_agent_run_sends_the_tenant_connection_key(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", PROCESS_KEY)
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "sf.agent.yaml").write_text(_agent_yaml())
    runtime = AgentRuntime(config_dir=str(tmp_path))
    await runtime.bootstrap()
    with respx.mock:
        route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
        result = await runtime.run(
            "sf",
            "hola",
            "sesion-tenant",
            connections={"shockfront": {"api_key": TENANT_KEY}},
        )
    assert route.calls.last.request.headers["x-shockfront-key"] == TENANT_KEY
    assert TENANT_KEY not in str(result)
    assert PROCESS_KEY not in str(result)


async def test_agent_run_reads_shockfront_from_connections_yaml(tmp_path, monkeypatch):
    monkeypatch.delenv("SHOCKFRONT_KEY", raising=False)
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "sf.agent.yaml").write_text(_agent_yaml())
    (tmp_path / "connections.yaml").write_text(
        yaml.safe_dump({"connections": {"shockfront": {"api_key": TENANT_KEY}}})
    )
    runtime = AgentRuntime(config_dir=str(tmp_path))
    await runtime.bootstrap()
    with respx.mock:
        route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
        await runtime.run("sf", "hola", "sesion-file")
    assert route.calls.last.request.headers["x-shockfront-key"] == TENANT_KEY
