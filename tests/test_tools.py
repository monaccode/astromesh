import pytest

from astromesh.core.tools import ToolRegistry, ToolType


@pytest.fixture
def registry():
    return ToolRegistry()


async def double_handler(x: int):
    return {"result": x * 2}


def test_register_internal_tool(registry):
    registry.register_internal(
        name="double",
        handler=double_handler,
        description="Doubles a number",
        parameters={"type": "object", "properties": {"x": {"type": "integer"}}},
    )
    assert "double" in registry._tools
    assert registry._tools["double"].tool_type == ToolType.INTERNAL
    assert registry._tools["double"].handler is double_handler


@pytest.mark.asyncio
async def test_execute_internal_tool(registry):
    registry.register_internal(
        name="double",
        handler=double_handler,
        description="Doubles a number",
        parameters={"type": "object", "properties": {"x": {"type": "integer"}}},
    )
    result = await registry.execute("double", {"x": 5})
    assert result == {"result": 10}


@pytest.mark.asyncio
async def test_execute_missing_tool(registry):
    result = await registry.execute("nonexistent", {})
    assert "error" in result
    assert "not found" in result["error"]


def test_get_tool_schemas(registry):
    registry.register_internal(
        name="tool_a",
        handler=double_handler,
        description="Tool A",
        parameters={"type": "object", "properties": {"x": {"type": "integer"}}},
    )
    registry.register_internal(
        name="tool_b",
        handler=double_handler,
        description="Tool B",
        parameters={"type": "object", "properties": {"y": {"type": "string"}}},
    )
    schemas = registry.get_tool_schemas()
    assert len(schemas) == 2
    assert schemas[0]["type"] == "function"
    assert "function" in schemas[0]
    assert schemas[0]["function"]["name"] == "tool_a"
    assert schemas[1]["function"]["name"] == "tool_b"
    assert "parameters" in schemas[0]["function"]


def test_get_tool_schemas_filtered(registry):
    for n in ("admin_tool", "public_tool"):
        registry.register_internal(name=n, handler=double_handler, description=n, parameters={})
    names = lambda ps: [s["function"]["name"] for s in registry.get_tool_schemas(ps)]  # noqa: E731
    assert {"admin_tool", "public_tool"} <= set(names(None))
    assert names({"public_tool"}) == ["public_tool"]
    assert names(frozenset()) == []


async def test_hidden_tool_has_no_schema_and_does_not_execute(registry):
    calls = []

    async def handler(**kwargs):
        calls.append(kwargs)
        return {"ok": True}

    registry.register_internal(
        name="x", handler=handler, description="d", parameters={}, hidden=True
    )
    assert registry.get_tool_schemas() == []
    assert registry.get_tool_schemas({"x"}) == []
    assert await registry.execute("x", {}) == {"error": "Tool 'x' not found"}
    assert calls == []

    registry._tools["x"].hidden = False
    assert [s["function"]["name"] for s in registry.get_tool_schemas()] == ["x"]
    assert await registry.execute("x", {}) == {"ok": True}
    assert calls == [{}]


class _PendingHandler:
    def __init__(self, pendiente=True):
        self.pendiente = pendiente
        self.prepared = []

    async def preparar_tool(self, tool):
        self.prepared.append(tool.name)
        tool.hidden = False

    async def __call__(self, **kwargs):
        return {}


async def test_preparar_calls_pending_handlers_within_permitidas(registry):
    dentro, fuera, lista = _PendingHandler(), _PendingHandler(), _PendingHandler(pendiente=False)
    for name, handler in (("dentro", dentro), ("fuera", fuera), ("lista", lista)):
        registry.register_internal(
            name=name, handler=handler, description="", parameters={}, hidden=True
        )
    assert registry.necesita_preparar is True

    await registry.preparar({"dentro", "lista"})

    assert dentro.prepared == ["dentro"]
    assert fuera.prepared == []
    assert lista.prepared == []  # nothing pending: not asked
    assert registry._tools["dentro"].hidden is False
    assert registry._tools["fuera"].hidden is True


async def test_necesita_preparar_is_false_without_pending_handlers(registry):
    registry.register_internal(
        name="double", handler=double_handler, description="d", parameters={}
    )
    registry.register_internal(
        name="r", handler=_PendingHandler(pendiente=False), description="", parameters={}
    )
    assert registry.necesita_preparar is False
