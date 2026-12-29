"""X-Shockfront-Session on model calls that go to Shockfront."""

import hashlib

import httpx
import pytest
import respx
import yaml

from astromesh.errors import ModelProviderError
from astromesh.providers.openai_compat import OpenAICompatProvider
from astromesh.providers.run_session import bind_run_session, derive_session, reset_run_session
from astromesh.providers.shockfront import ShockfrontProvider
from astromesh.runtime.engine import AgentRuntime

BASE = "https://edge.test/managed/v1"
URL = BASE + "/chat/completions"
KEY = "sf_live_test"
MESSAGES = [{"role": "user", "content": "hola"}]
OK = {
    "id": "chatcmpl-1",
    "object": "chat.completion",
    "model": "gpt-4o-mini",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
}


def _shockfront():
    return ShockfrontProvider({"base_url": BASE, "model": "soporte-rapido", "api_key": KEY})


@pytest.fixture
def bound_session():
    token = bind_run_session("run-42")
    yield "run-42"
    reset_run_session(token)


@respx.mock
async def test_managed_call_sends_the_run_session(bound_session):
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    await _shockfront().complete(MESSAGES)
    assert route.calls.last.request.headers["x-shockfront-session"] == bound_session


@respx.mock
async def test_managed_call_without_a_run_omits_the_session():
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    await _shockfront().complete(MESSAGES)
    assert "x-shockfront-session" not in route.calls.last.request.headers


@respx.mock
async def test_invalid_session_is_hashed():
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    raw = "whatsapp:+54911 5555"
    token = bind_run_session(raw)
    try:
        await _shockfront().complete(MESSAGES)
    finally:
        reset_run_session(token)
    expected = "sha256-" + hashlib.sha256(raw.encode()).hexdigest()
    assert route.calls.last.request.headers["x-shockfront-session"] == expected
    assert derive_session(raw) == expected


@respx.mock
async def test_gateway_openai_compat_sends_the_session(bound_session):
    base = "https://gw.test/v1"
    route = respx.post(base + "/chat/completions").mock(return_value=httpx.Response(200, json=OK))
    provider = OpenAICompatProvider(
        {
            "base_url": base,
            "model": "gpt-4o-mini",
            "api_key": "k",
            "headers": {"X-Shockfront-Key": KEY},
        }
    )
    await provider.complete(MESSAGES)
    assert route.calls.last.request.headers["x-shockfront-session"] == bound_session


@respx.mock
async def test_plain_openai_compat_does_not_send_the_session(bound_session):
    base = "https://api.test/v1"
    route = respx.post(base + "/chat/completions").mock(return_value=httpx.Response(200, json=OK))
    provider = OpenAICompatProvider({"base_url": base, "model": "gpt-4o-mini", "api_key": "k"})
    await provider.complete(MESSAGES)
    assert "x-shockfront-session" not in route.calls.last.request.headers


@respx.mock
async def test_stream_sends_the_run_session(bound_session):
    chunk = (
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"content":"hi"},'
        '"finish_reason":null}]}\n\n'
        "data: [DONE]\n\n"
    )
    route = respx.post(URL).mock(return_value=httpx.Response(200, text=chunk))
    seen = [item async for item in _shockfront().stream(MESSAGES)]
    assert seen
    assert route.calls.last.request.headers["x-shockfront-session"] == bound_session


async def test_agent_run_sends_its_session(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", KEY)
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "sf.agent.yaml").write_text(
        yaml.safe_dump(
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
    )
    runtime = AgentRuntime(config_dir=str(tmp_path))
    await runtime.bootstrap()
    with respx.mock:
        route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
        await runtime.run("sf", "hola", "sesion-e2e")
    assert route.calls.last.request.headers["x-shockfront-session"] == "sesion-e2e"


def test_configured_session_header_is_rejected():
    with pytest.raises(ModelProviderError, match="X-Shockfront-Session"):
        OpenAICompatProvider(
            {
                "base_url": "https://gw.test/v1",
                "model": "gpt-4o-mini",
                "api_key": "k",
                "headers": {"X-Shockfront-Session": "fixed"},
            }
        )
