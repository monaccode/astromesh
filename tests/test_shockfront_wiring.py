"""La fuente `shockfront` en el engine: build_candidate_provider, providerRef y el e2e sin fallback."""

import logging

import httpx
import pytest
import respx
import yaml

from astromesh.errors import ProviderBlockedError
from astromesh.providers.shockfront import ShockfrontProvider
from astromesh.runtime.engine import AgentRuntime, build_candidate_provider
from astromesh.runtime.provider_registry import resolve_block

CUSTOM_EDGE = "https://gw.example.test/managed/v1/"


def test_build_candidate_provider_shockfront_defaults(monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", "k")
    p = build_candidate_provider({"source": "shockfront", "model": "soporte-rapido"})
    assert isinstance(p, ShockfrontProvider)
    assert p.base_url == "https://gw.shockfront.ai/managed/v1"
    assert p.model == "soporte-rapido"
    assert p.api_key_env == "SHOCKFRONT_KEY"


def test_build_candidate_provider_shockfront_overrides(monkeypatch):
    monkeypatch.setenv("MY_SF_KEY", "k")
    p = build_candidate_provider(
        {
            "source": "shockfront",
            "model": "a",
            "endpoint": CUSTOM_EDGE,
            "api_key_env": "MY_SF_KEY",
            "timeout": 30,
            "temperature": 0.2,
        }
    )
    assert p.base_url == CUSTOM_EDGE.rstrip("/")
    assert p.api_key_env == "MY_SF_KEY"
    assert p.timeout == 30.0
    assert p.parameters == {"temperature": 0.2}


def test_missing_alias_is_skipped(caplog):
    with caplog.at_level(logging.WARNING):
        assert build_candidate_provider({"source": "shockfront"}) is None
        assert build_candidate_provider({"source": "shockfront", "model": "  "}) is None
    assert "no 'model'" in caplog.text


def test_missing_alias_warning_does_not_leak_the_key(caplog):
    with caplog.at_level(logging.WARNING):
        build_candidate_provider({"source": "shockfront", "api_key": "sf_live_secreto"})
    assert "sf_live_secreto" not in caplog.text


def test_headers_key_is_warned_and_ignored(caplog, monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", "la-del-env")
    with caplog.at_level(logging.WARNING):
        p = build_candidate_provider(
            {
                "source": "shockfront",
                "model": "a",
                "headers": {"X-Shockfront-Key": "other"},
            }
        )
    assert isinstance(p, ShockfrontProvider)
    assert "'headers'" in caplog.text
    assert p._extra_headers == {"X-Shockfront-Key": "la-del-env"}


def test_missing_key_still_builds(monkeypatch):
    monkeypatch.delenv("SHOCKFRONT_KEY", raising=False)
    p = build_candidate_provider({"source": "shockfront", "model": "a"})
    assert isinstance(p, ShockfrontProvider)


def test_provider_ref_type_shockfront():
    reg = {
        "sf": {
            "type": "shockfront",
            "endpoint": "https://edge.test/managed/v1",
            "api_key_env": "SF_KEY",
            "models": ["soporte-rapido"],
        }
    }
    p = build_candidate_provider(resolve_block({"providerRef": "sf"}, reg))
    assert isinstance(p, ShockfrontProvider)
    assert (p.base_url, p.api_key_env, p.model) == (
        "https://edge.test/managed/v1",
        "SF_KEY",
        "soporte-rapido",
    )
    # an agent-level model overrides models[0]:
    other = build_candidate_provider(resolve_block({"providerRef": "sf", "model": "otro"}, reg))
    assert other.model == "otro"


def test_provider_ref_without_models_uses_the_ref_name_as_alias():
    # resolve_block falls back to the entry name, so `models: [<alias>]` is required in practice.
    reg = {"sf": {"type": "shockfront", "endpoint": "https://edge.test/managed/v1"}}
    p = build_candidate_provider(resolve_block({"providerRef": "sf"}, reg))
    assert isinstance(p, ShockfrontProvider)
    assert p.model == "sf"


EDGE = "https://edge.test/managed/v1/chat/completions"
OLLAMA = "http://ollama.test:11434/api/chat"


def _blocked_body(code):
    return {
        "error": {
            "type": "shockfront_blocked",
            "code": code,
            "message": f"Request blocked by policy ({code})",
        }
    }


async def _runtime(tmp_path, monkeypatch):
    """Runtime real desde YAML; el patrón ReAct real corre (no se reemplaza `execute`)."""
    monkeypatch.setenv("SHOCKFRONT_KEY", "sf_live_test")
    agent = {
        "apiVersion": "astromesh/v1",
        "kind": "Agent",
        "metadata": {"name": "sf-agent", "version": "0.1.0"},
        "spec": {
            "identity": {"description": "demo"},
            "model": {
                "primary": {
                    "source": "shockfront",
                    "model": "soporte-rapido",
                    "endpoint": "https://edge.test/managed/v1",
                },
                "fallback": {
                    "source": "ollama",
                    "model": "llama3",
                    "endpoint": "http://ollama.test:11434",
                },
                # Both candidates estimate cost 0, so cost_optimized keeps YAML order (stable
                # sort) and the edge is tried first.
                "routing": {"strategy": "cost_optimized"},
            },
            "prompts": {"system": "sos un agente"},
            "orchestration": {"pattern": "react", "max_iterations": 2},
        },
    }
    config_dir = tmp_path / "config"
    (config_dir / "agents").mkdir(parents=True)
    (config_dir / "agents" / "sf-agent.agent.yaml").write_text(yaml.safe_dump(agent))
    runtime = AgentRuntime(config_dir=str(config_dir))
    await runtime.bootstrap()
    assert "sf-agent" in runtime._agents, runtime._agent_errors
    return runtime


async def test_block_never_reaches_direct_fallback(tmp_path, monkeypatch):
    runtime = await _runtime(tmp_path, monkeypatch)
    # assert_all_called=False: the Ollama stub may be correctly left uncalled.
    with respx.mock(assert_all_called=False) as router:
        edge_route = router.post(EDGE).mock(
            return_value=httpx.Response(403, json=_blocked_body("pii.input"))
        )
        ollama_route = router.post(OLLAMA).mock(
            return_value=httpx.Response(
                200,
                json={"message": {"role": "assistant", "content": "desde ollama"}, "done": True},
            )
        )

        with pytest.raises(ProviderBlockedError) as exc:
            await runtime._agents["sf-agent"].run("hola", session_id="s1")

        assert exc.value.rule == "pii.input"
        assert ollama_route.call_count == 0
        assert edge_route.call_count == 1


async def test_managed_error_does_fail_over(tmp_path, monkeypatch):
    runtime = await _runtime(tmp_path, monkeypatch)
    # assert_all_called=False: the Ollama stub may be correctly left uncalled.
    with respx.mock(assert_all_called=False) as router:
        edge_route = router.post(EDGE).mock(
            return_value=httpx.Response(
                404,
                json={
                    "error": {
                        "type": "shockfront_error",
                        "code": "managed.unknown_model",
                        "message": "unknown alias",
                    }
                },
            )
        )
        ollama_route = router.post(OLLAMA).mock(
            return_value=httpx.Response(
                200,
                json={"message": {"role": "assistant", "content": "desde ollama"}, "done": True},
            )
        )

        result = await runtime._agents["sf-agent"].run("hola", session_id="s1")

        assert "desde ollama" in str(result)
        assert edge_route.call_count == 1
        assert ollama_route.call_count == 1


async def test_a_block_is_logged_at_info_without_traceback_or_prompt(tmp_path, monkeypatch, caplog):
    from unittest.mock import AsyncMock

    runtime = await _runtime(tmp_path, monkeypatch)
    agent = runtime._agents["sf-agent"]
    agent._memory.record_run = AsyncMock()
    with respx.mock(assert_all_called=False) as router:
        router.post(EDGE).mock(return_value=httpx.Response(403, json=_blocked_body("pii.input")))
        with caplog.at_level(logging.DEBUG), pytest.raises(ProviderBlockedError):
            await agent.run("mi dni es 12345678", session_id="s-block")

    # (debug-level token-count noise with exc_info is unrelated to the run outcome)
    assert not [r for r in caplog.records if r.exc_info and r.levelno >= logging.INFO]
    assert not [r for r in caplog.records if "agent.run failed" in r.getMessage()]
    blocked = [r for r in caplog.records if "agent.run blocked" in r.getMessage()]
    assert len(blocked) == 1
    assert blocked[0].levelno == logging.INFO
    assert "sf-agent" in blocked[0].getMessage()
    assert "s-block" in blocked[0].getMessage()
    assert "pii.input" in blocked[0].getMessage()
    engine_text = " ".join(
        r.getMessage() for r in caplog.records if r.name.startswith("astromesh.runtime")
    )
    assert "12345678" not in engine_text

    kwargs = agent._memory.record_run.await_args.kwargs
    assert kwargs["resultado"] == "blocked"
    assert kwargs["regla"] == "pii.input"
    assert kwargs["query"] is None


async def _runtime_with(tmp_path, monkeypatch, model_spec, name="mix-agent"):
    monkeypatch.setenv("SHOCKFRONT_KEY", "sf_live_secreto")
    agent = {
        "apiVersion": "astromesh/v1",
        "kind": "Agent",
        "metadata": {"name": name, "version": "0.1.0"},
        "spec": {
            "identity": {"description": "demo"},
            "model": model_spec,
            "prompts": {"system": "sos un agente"},
            "orchestration": {"pattern": "react", "max_iterations": 2},
        },
    }
    config_dir = tmp_path / "config"
    (config_dir / "agents").mkdir(parents=True)
    (config_dir / "agents" / f"{name}.agent.yaml").write_text(yaml.safe_dump(agent))
    runtime = AgentRuntime(config_dir=str(config_dir))
    await runtime.bootstrap()
    assert name in runtime._agents, runtime._agent_errors
    return runtime


_SF = {
    "source": "shockfront",
    "model": "soporte-rapido",
    "endpoint": "https://edge.test/managed/v1",
}
_OLLAMA = {"source": "ollama", "model": "llama3", "endpoint": "http://ollama.test:11434"}


@pytest.mark.parametrize("strategy", ["latency_optimized", "round_robin"])
async def test_mixed_router_under_reordering_strategy_warns(
    tmp_path, monkeypatch, caplog, strategy
):
    spec = {"primary": _SF, "fallback": _OLLAMA, "routing": {"strategy": strategy}}
    with caplog.at_level(logging.WARNING):
        await _runtime_with(tmp_path, monkeypatch, spec)
    warnings = [r.getMessage() for r in caplog.records if "mixes shockfront" in r.getMessage()]
    assert len(warnings) == 1
    assert "mix-agent" in warnings[0]
    assert "default" in warnings[0]
    assert strategy in warnings[0]
    assert "sf_live_secreto" not in caplog.text


@pytest.mark.parametrize(
    "spec",
    [
        {"primary": _SF, "fallback": _OLLAMA, "routing": {"strategy": "cost_optimized"}},
        {
            "primary": _SF,
            "fallback": dict(_SF, model="otro"),
            "routing": {"strategy": "round_robin"},
        },
        {"primary": _OLLAMA, "routing": {"strategy": "latency_optimized"}},
    ],
    ids=["order-preserving", "all-shockfront", "no-shockfront"],
)
async def test_no_mix_warning_otherwise(tmp_path, monkeypatch, caplog, spec):
    with caplog.at_level(logging.WARNING):
        await _runtime_with(tmp_path, monkeypatch, spec)
    assert "mixes shockfront" not in caplog.text


async def test_uses_shockfront(tmp_path, monkeypatch):
    runtime = await _runtime_with(tmp_path, monkeypatch, {"primary": _OLLAMA, "fallback": _SF})
    assert runtime.uses_shockfront("mix-agent") is True
    assert runtime.uses_shockfront("does-not-exist") is False


async def test_uses_shockfront_false_without_shockfront(tmp_path, monkeypatch):
    runtime = await _runtime_with(tmp_path, monkeypatch, {"primary": _OLLAMA})
    assert runtime.uses_shockfront("mix-agent") is False


async def test_engine_refuses_provider_override_for_a_shockfront_agent(tmp_path, monkeypatch):
    from astromesh.errors import ProviderOverrideNotAllowed

    runtime = await _runtime_with(tmp_path, monkeypatch, {"primary": _OLLAMA, "fallback": _SF})
    override = {"_provider_override": {"name": "openai", "key": "sk-x"}}
    with respx.mock(assert_all_called=False) as router:
        edge = router.post(EDGE).mock(return_value=httpx.Response(500))
        with pytest.raises(ProviderOverrideNotAllowed) as exc:
            await runtime.run("mix-agent", "hola", "s1", context=override)
        assert edge.call_count == 0
    assert exc.value.code == "provider_override_not_allowed"
    assert "sk-x" not in str(exc.value)


async def test_engine_keeps_provider_override_for_a_direct_agent(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    from astromesh.providers.base import CompletionResponse

    runtime = await _runtime_with(tmp_path, monkeypatch, {"primary": _OLLAMA})
    fake = MagicMock()
    fake.complete = AsyncMock(
        return_value=CompletionResponse(
            content="desde byok", model="m", provider="openai", usage={}, latency_ms=0, cost=0
        )
    )
    monkeypatch.setattr("astromesh.providers.factory.create_provider", lambda *a, **k: fake)
    override = {"_provider_override": {"name": "openai", "key": "sk-x"}}
    result = await runtime.run("mix-agent", "hola", "s1", context=override)
    assert "desde byok" in str(result)
    assert fake.complete.await_count >= 1
