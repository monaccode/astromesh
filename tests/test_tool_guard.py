"""External tool guard: public hook, survives reload, covers workflow tool steps."""

import pytest
import yaml

from astromesh.core.tools import ToolRegistry
from astromesh.runtime.engine import AgentRuntime
from astromesh.workflow.executor import StepExecutor
from astromesh.workflow.models import StepSpec


def _config(name: str) -> dict:
    return {
        "apiVersion": "astromesh/v1",
        "kind": "Agent",
        "metadata": {"name": name, "version": "0.1.0", "namespace": "test"},
        "spec": {
            "model": {"primary": {"provider": "ollama", "model": "llama3:8b"}},
            "prompts": {"system": "You are a test agent."},
            "orchestration": {"pattern": "react", "max_iterations": 3},
        },
    }


def _write(tmp_path, name: str) -> None:
    (tmp_path / "agents" / f"{name}.agent.yaml").write_text(yaml.safe_dump(_config(name)))


async def _echo(text: str):
    return {"text": text}


def _block_guard(blocked: str):
    async def guard(execute, tool_name, arguments, context):
        if tool_name == blocked:
            return {"error": "blocked"}
        return await execute(tool_name, arguments, context)

    return guard


@pytest.fixture
async def runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTROMESH_PERSIST_AGENTS", "1")
    (tmp_path / "agents").mkdir()
    _write(tmp_path, "uno")
    rt = AgentRuntime(config_dir=str(tmp_path))
    await rt.bootstrap()
    rt.tool_registry("uno").register_internal(
        "echo",
        _echo,
        "Echo",
        {"type": "object", "properties": {"text": {"type": "string"}}},
    )
    return rt


async def test_guard_blocks_without_private_attributes(runtime):
    runtime.add_tool_guard(_block_guard("echo"), agent="uno")
    result = await runtime.tool_registry("uno").execute("echo", {"text": "hola"})
    assert result == {"error": "blocked"}


async def test_guard_survives_reload(runtime, tmp_path):
    runtime.add_tool_guard(_block_guard("echo"), agent="uno")
    before = runtime.tool_registry("uno")
    _write(tmp_path, "uno")
    await runtime.reload()
    after = runtime.tool_registry("uno")
    assert after is not before
    after.register_internal(
        "echo",
        _echo,
        "Echo",
        {"type": "object", "properties": {"text": {"type": "string"}}},
    )
    result = await after.execute("echo", {"text": "hola"})
    assert result == {"error": "blocked"}


async def test_runtime_guard_covers_workflow_tool_step(runtime):
    registry = ToolRegistry()
    registry.register_internal(
        "echo",
        _echo,
        "Echo",
        {"type": "object", "properties": {"text": {"type": "string"}}},
    )
    runtime.attach_tool_registry(registry)
    runtime.add_tool_guard(_block_guard("echo"))
    executor = StepExecutor(runtime=runtime, tool_registry=registry)
    step = StepSpec(name="paso", tool="echo", arguments={"text": "hola"})
    result = await executor.execute_step(step, {})
    assert result.output == {"error": "blocked"}


async def test_unknown_agent_is_rejected(runtime):
    with pytest.raises(ValueError, match="not found"):
        runtime.add_tool_guard(_block_guard("echo"), agent="nadie")


async def test_unguarded_call_is_unchanged(runtime):
    result = await runtime.tool_registry("uno").execute("echo", {"text": "hola"})
    assert result == {"text": "hola"}
