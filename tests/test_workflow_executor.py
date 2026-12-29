# tests/test_workflow_executor.py
import asyncio
from unittest.mock import AsyncMock

import pytest

from astromesh.workflow.executor import StepExecutor
from astromesh.workflow.models import RetryConfig, StepSpec, StepStatus


@pytest.fixture
def mock_runtime():
    runtime = AsyncMock()
    runtime.run = AsyncMock(return_value={"answer": "researched data", "steps": []})
    return runtime


@pytest.fixture
def mock_tool_registry():
    registry = AsyncMock()
    registry.execute = AsyncMock(return_value={"result": "stored"})
    return registry


@pytest.fixture
def executor(mock_runtime, mock_tool_registry):
    return StepExecutor(runtime=mock_runtime, tool_registry=mock_tool_registry)


class TestAgentStep:
    async def test_basic_agent_step(self, executor, mock_runtime):
        step = StepSpec(
            name="research", agent="web-researcher", input_template="{{ trigger.query }}"
        )
        ctx = {"trigger": {"query": "Tell me about Acme Corp"}, "steps": {}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.SUCCESS
        assert result.output == {"answer": "researched data", "steps": []}

    async def test_agent_step_with_step_reference(self, executor, mock_runtime):
        step = StepSpec(
            name="qualify", agent="qualifier", input_template="{{ steps.research.output }}"
        )
        ctx = {
            "trigger": {},
            "steps": {"research": {"output": {"answer": "data about Acme"}}},
        }
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.SUCCESS

    async def test_agent_step_corre_con_desde_humano_false(self, executor, mock_runtime):
        """IMPORTANT 4 (revisión final del gate de confirmación): ningún
        test en el repo referenciaba `desde_humano` en este seam
        (`workflow/executor.py:_run_agent`) — un reviewer mutó el guard a
        `True` y la suite entera siguió en verde mientras se abría un
        agujero vivo: el primer paso de una cadena recibe literalmente
        `{{ trigger.query }}` (el texto de la persona) y, con
        `desde_humano=True`, un "si" en el disparador auto-confirmaría
        cualquier pendiente de la sesión. Espeja
        `tests/test_agent_as_tool.py:134`, que cubre el mismo contrato para
        la tool `type: agent`.
        """
        step = StepSpec(
            name="research", agent="web-researcher", input_template="{{ trigger.query }}"
        )
        ctx = {"trigger": {"query": "si"}, "steps": {}}

        await executor.execute_step(step, ctx)

        mock_runtime.run.assert_called_once()
        _, kwargs = mock_runtime.run.call_args
        assert kwargs["desde_humano"] is False

    async def test_agent_step_recibe_las_connections_de_la_corrida(
        self, mock_runtime, mock_tool_registry
    ):
        executor = StepExecutor(
            runtime=mock_runtime,
            tool_registry=mock_tool_registry,
            connections={"shockfront": {"api_key": "sf_tenant"}},
        )
        step = StepSpec(name="research", agent="web-researcher", input_template="hola")
        await executor.execute_step(step, {"trigger": {}, "steps": {}})
        _, kwargs = mock_runtime.run.call_args
        assert kwargs["connections"] == {"shockfront": {"api_key": "sf_tenant"}}

    async def test_agent_step_error(self, executor, mock_runtime):
        mock_runtime.run.side_effect = Exception("agent crashed")
        step = StepSpec(name="broken", agent="bad-agent", input_template="go")
        ctx = {"trigger": {}, "steps": {}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.ERROR
        assert "agent crashed" in result.error


class TestToolStep:
    async def test_basic_tool_step(self, executor, mock_tool_registry):
        step = StepSpec(name="store", tool="cache_store", arguments={"key": "k", "value": "v"})
        ctx = {"trigger": {}, "steps": {}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.SUCCESS
        assert result.output == {"result": "stored"}

    async def test_tool_step_with_template_args(self, executor, mock_tool_registry):
        step = StepSpec(
            name="store",
            tool="cache_store",
            arguments={"key": "lead_{{ trigger.id }}", "value": "{{ steps.prev.output }}"},
        )
        ctx = {"trigger": {"id": "123"}, "steps": {"prev": {"output": "some data"}}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.SUCCESS
        # Verify arguments were template-rendered
        call_args = mock_tool_registry.execute.call_args
        assert call_args[0][1]["key"] == "lead_123"

    async def test_tool_step_recibe_connections_fuera_de_los_argumentos(
        self, mock_runtime, mock_tool_registry
    ):
        executor = StepExecutor(
            runtime=mock_runtime,
            tool_registry=mock_tool_registry,
            session_id="run-1",
            connections={"shockfront": {"api_key": "sf_tenant"}},
        )
        step = StepSpec(name="store", tool="cache_store", arguments={"key": "k"})
        await executor.execute_step(step, {"trigger": {}, "steps": {}})
        args, _kwargs = mock_tool_registry.execute.call_args
        assert args[1] == {"key": "k"}
        assert "sf_tenant" not in str(args[1])
        assert args[2]["connections"] == {"shockfront": {"api_key": "sf_tenant"}}
        assert args[2]["session"] == "run-1"


class TestSwitchStep:
    async def test_switch_when_true(self, executor):
        step = StepSpec(
            name="decide",
            switch=[
                {"when": "{{ steps.score.output.value > 7 }}", "goto": "high"},
                {"default": True, "goto": "low"},
            ],
        )
        ctx = {"trigger": {}, "steps": {"score": {"output": {"value": 9}}}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.SUCCESS
        assert result.output == {"goto": "high"}

    async def test_switch_default(self, executor):
        step = StepSpec(
            name="decide",
            switch=[
                {"when": "{{ steps.score.output.value > 7 }}", "goto": "high"},
                {"default": True, "goto": "low"},
            ],
        )
        ctx = {"trigger": {}, "steps": {"score": {"output": {"value": 3}}}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.SUCCESS
        assert result.output == {"goto": "low"}

    async def test_switch_no_match_no_default(self, executor):
        step = StepSpec(
            name="decide",
            switch=[{"when": "{{ False }}", "goto": "never"}],
        )
        ctx = {"trigger": {}, "steps": {}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.SUCCESS
        assert result.output == {"goto": None}


class TestRetry:
    async def test_retry_on_failure(self, executor, mock_runtime):
        call_count = 0

        async def flaky_run(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise Exception("transient error")
            return {"answer": "success", "steps": []}

        mock_runtime.run = flaky_run
        step = StepSpec(
            name="flaky",
            agent="flaky-agent",
            input_template="go",
            retry=RetryConfig(max_attempts=3, backoff="fixed", initial_delay_seconds=0.01),
        )
        ctx = {"trigger": {}, "steps": {}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.SUCCESS
        assert call_count == 3

    async def test_retry_exhausted(self, executor, mock_runtime):
        mock_runtime.run = AsyncMock(side_effect=Exception("always fails"))
        step = StepSpec(
            name="doomed",
            agent="bad-agent",
            input_template="go",
            retry=RetryConfig(max_attempts=2, backoff="fixed", initial_delay_seconds=0.01),
        )
        ctx = {"trigger": {}, "steps": {}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.ERROR
        assert mock_runtime.run.call_count == 2


class TestTimeout:
    async def test_step_timeout(self, executor, mock_runtime):
        async def slow_run(*args, **kwargs):
            await asyncio.sleep(10)
            return {"answer": "too late"}

        mock_runtime.run = slow_run
        step = StepSpec(
            name="slow",
            agent="slow-agent",
            input_template="go",
            timeout_seconds=1,
        )
        ctx = {"trigger": {}, "steps": {}}
        result = await executor.execute_step(step, ctx)
        assert result.status == StepStatus.ERROR
        assert "timeout" in result.error.lower() or "timed out" in result.error.lower()


def test_render_y_when_del_workflow_en_sandbox(executor):
    """`when` y argumentos vienen del YAML del workflow: corren en sandbox."""
    from jinja2.exceptions import SecurityError

    payload = "{{ cycler.__init__.__globals__.os.getcwd() }}"
    with pytest.raises(SecurityError):
        executor._render(payload, {})
    for strict in (False, True):
        with pytest.raises(SecurityError):
            executor._eval_condition(payload, {}, strict)
    assert (
        executor._render("{{ steps.a.output | upper }}", {"steps": {"a": {"output": "x"}}}) == "X"
    )


async def test_agent_run_timeout_propaga_sin_reintentos(executor, mock_runtime):
    from astromesh.errors import AgentRunTimeout

    mock_runtime.run = AsyncMock(side_effect=AgentRunTimeout("a", 60))
    step = StepSpec(
        name="s",
        agent="a",
        input_template="q",
        retry=RetryConfig(max_attempts=3, initial_delay_seconds=0),
    )
    with pytest.raises(AgentRunTimeout):
        await executor.execute_step(step, {"trigger": {}, "steps": {}})
    assert mock_runtime.run.await_count == 1


async def test_provider_blocked_propaga_sin_reintentos(executor, mock_runtime):
    from astromesh.errors import ProviderBlockedError

    mock_runtime.run = AsyncMock(side_effect=ProviderBlockedError("blocked", rule="pii.input"))
    step = StepSpec(
        name="s",
        agent="a",
        input_template="q",
        retry=RetryConfig(max_attempts=3, initial_delay_seconds=0),
        on_error="otro",
    )
    with pytest.raises(ProviderBlockedError):
        await executor.execute_step(step, {"trigger": {}, "steps": {}})
    assert mock_runtime.run.await_count == 1
