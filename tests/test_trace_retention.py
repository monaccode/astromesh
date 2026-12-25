"""ASTROMESH_TRACES: with the switch off, no text of a run is retained or exported.

Also covers InternalCollector's index, which must not outlive its deque.
"""

import logging

import pytest
import yaml

from astromesh.api.routes import agents as agents_module
from astromesh.api.routes.traces import set_collector
from astromesh.channels.event_bus import ChannelEvent, ChannelEventBus
from astromesh.observability.collector import Collector, InternalCollector
from astromesh.observability.setup import reset_observability, setup_observability
from astromesh.observability.tracing import TracingContext
from astromesh.providers.base import CompletionResponse
from astromesh.runtime.engine import AgentRuntime
from astromesh.workflow import WorkflowEngine
from astromesh.workflow.models import StepSpec, WorkflowSpec

MARKER = "MARKER-7f3a-confidential"
OFF = ["0", "false", "no", "off", "OFF", "False", " No "]
ON = [None, "", "1", "true", "yes", "on", "ON"]


@pytest.fixture(autouse=True)
def _clean_observability():
    reset_observability()
    yield
    reset_observability()


def _set(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("ASTROMESH_TRACES", raising=False)
    else:
        monkeypatch.setenv("ASTROMESH_TRACES", value)


class _Recorder(Collector):
    """Stands for any collector, OTLP included: it only records what it is handed."""

    def __init__(self):
        self.agents = []

    async def emit_trace(self, ctx):
        self.agents.append(ctx.agent_name)


class _Pattern:
    def __init__(self, tool=None, fails=False):
        self.tool = tool
        self.fails = fails

    async def execute(self, query, context, model_fn, tool_fn, tools, max_iterations=10):
        await model_fn([{"role": "user", "content": query}], tools)
        if self.tool:
            await tool_fn(self.tool, {"query": "read it"})
        if self.fails:
            raise RuntimeError(f"failed on {MARKER}")
        return {"answer": "done", "steps": []}


async def _route(messages, tools=None, **kwargs):
    return CompletionResponse(
        content="ok",
        model="m",
        provider="fake",
        usage={"input_tokens": 1, "output_tokens": 1},
        latency_ms=1.0,
        cost=0.0,
    )


async def _runtime(tmp_path) -> AgentRuntime:
    """`parent` has `child` as a tool, and `child` reads the marker from its own tool."""
    agents_dir = tmp_path / "config" / "agents"
    agents_dir.mkdir(parents=True)
    for name in ("parent", "child"):
        spec = {
            "identity": {"description": name},
            "model": {"primary": {"provider": "ollama", "model": "llama3"}},
            "prompts": {"system": f"you are {name}"},
        }
        if name == "parent":
            spec["tools"] = [{"name": "child", "type": "agent", "agent": "child"}]
        manifest = {
            "apiVersion": "astromesh/v1",
            "kind": "Agent",
            "metadata": {"name": name, "version": "0.1.0"},
            "spec": spec,
        }
        (agents_dir / f"{name}.agent.yaml").write_text(yaml.safe_dump(manifest))
    runtime = AgentRuntime(config_dir=str(tmp_path / "config"))
    await runtime.bootstrap()

    async def read_document(**_kwargs):
        return {"text": MARKER}

    parent, child = runtime._agents["parent"], runtime._agents["child"]
    child._tools.register_internal(
        "read_document", read_document, "Reads a document", {"type": "object", "properties": {}}
    )
    parent._pattern, child._pattern = _Pattern("child"), _Pattern("read_document")
    for agent in (parent, child):
        agent._routers["default"].route = _route
    return runtime


async def _run_through_api(tmp_path, client, monkeypatch):
    monkeypatch.setattr(agents_module, "_runtime", await _runtime(tmp_path))
    set_collector(InternalCollector())
    run = await client.post("/v1/agents/child/run", json={"query": "hello"})
    assert run.status_code == 200, run.text
    # The caller still gets the trace of its own run, whatever the switch says.
    assert MARKER in run.text
    trace_id = run.json()["trace"]["trace_id"]
    return await client.get("/v1/traces/"), await client.get(f"/v1/traces/{trace_id}")


async def test_api_does_not_serve_the_run_when_off(tmp_path, client, monkeypatch):
    _set(monkeypatch, "off")
    listing, by_id = await _run_through_api(tmp_path, client, monkeypatch)
    assert listing.status_code == 200
    assert listing.json() == {"traces": []}
    assert by_id.status_code == 404
    assert MARKER not in listing.text + by_id.text


@pytest.mark.parametrize("value", [None, "on"])
async def test_api_serves_the_run_when_on(tmp_path, client, monkeypatch, value):
    _set(monkeypatch, value)
    listing, by_id = await _run_through_api(tmp_path, client, monkeypatch)
    assert MARKER in listing.text
    assert by_id.status_code == 200
    assert MARKER in by_id.text


@pytest.mark.parametrize(
    ("value", "emitted"), [*((v, False) for v in [*OFF, "disabled"]), *((v, True) for v in ON)]
)
async def test_values(tmp_path, monkeypatch, value, emitted):
    _set(monkeypatch, value)
    runtime = await _runtime(tmp_path)
    recorder = _Recorder()
    set_collector(recorder)
    await runtime.run("child", "hello", "s1")
    assert recorder.agents == (["child"] if emitted else [])


@pytest.mark.parametrize("value", ["on", "off"])
async def test_every_kind_of_run(tmp_path, monkeypatch, value):
    """Sub-agents, observed (streamed) runs, failed runs and workflow steps."""
    _set(monkeypatch, value)
    runtime = await _runtime(tmp_path)
    recorder = _Recorder()
    set_collector(recorder)

    def expect(*agents):
        assert recorder.agents == (list(agents) if value == "on" else [])
        recorder.agents.clear()

    events = []
    await runtime.run("parent", "hello", "s1", on_event=events.append)
    assert events
    expect("child", "parent")

    engine = WorkflowEngine(
        workflows_dir=str(tmp_path / "none"), runtime=runtime, tool_registry=None
    )
    await engine.bootstrap()
    engine.register_workflow(
        WorkflowSpec(name="wf", steps=[StepSpec(name="one", agent="child", input_template="hello")])
    )
    result = await engine.run("wf", {})
    assert result.status == "completed"
    expect("child")

    runtime._agents["child"]._pattern = _Pattern(fails=True)
    with pytest.raises(RuntimeError):
        await runtime.run("child", "hello", "s2")
    expect("child")


@pytest.mark.parametrize(("value", "warns"), [("disabled", True), ("off", False), (None, False)])
def test_unrecognised_value_warns_at_startup(monkeypatch, caplog, value, warns):
    _set(monkeypatch, value)
    logger = logging.getLogger("astromesh.observability.setup")
    logger.addHandler(caplog.handler)  # setup_logging() turns propagation off
    try:
        setup_observability({})
    finally:
        logger.removeHandler(caplog.handler)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any("ASTROMESH_TRACES" in r.getMessage() for r in warnings) is warns


@pytest.mark.parametrize(("value", "kept"), [("off", ["system"]), (None, ["in", "out", "system"])])
def test_channel_messages_are_not_buffered_when_off(monkeypatch, value, kept):
    """Live subscribers still get every message; only the replay buffer drops the text."""
    _set(monkeypatch, value)
    bus = ChannelEventBus()
    queue = bus.new_subscriber_queue()
    for direction in ("in", "out", "system"):
        bus.emit(ChannelEvent.create("bot", "whatsapp", direction, "+1", text=MARKER))
    assert queue.qsize() == 3
    assert [e.direction for e in bus.get_buffer_snapshot()] == kept


def _trace(trace_id: str, agent: str) -> TracingContext:
    ctx = TracingContext(agent_name=agent, session_id="s")
    ctx.trace_id = trace_id
    return ctx


async def test_index_drops_evicted_traces():
    collector = InternalCollector(max_traces=2)
    for trace_id in ("a", "b", "c"):
        await collector.emit_trace(_trace(trace_id, "x"))
    assert await collector.get_trace("a") is None
    assert set(collector._index) == {"b", "c"}


async def test_evicting_an_old_trace_keeps_a_newer_one_with_the_same_id():
    collector = InternalCollector(max_traces=2)
    await collector.emit_trace(_trace("shared", "child"))
    await collector.emit_trace(_trace("shared", "parent"))
    await collector.emit_trace(_trace("other", "x"))  # evicts the child
    assert (await collector.get_trace("shared"))["agent"] == "parent"
    await collector.emit_trace(_trace("last", "x"))  # evicts the parent
    assert await collector.get_trace("shared") is None
    assert set(collector._index) == {"other", "last"}
