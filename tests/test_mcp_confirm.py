"""`confirm` en una tool `type: mcp`: las de escritura llaman al servidor tras la compuerta.

Una tool `writes: true` vale con `mode: propose` (propone, como siempre) o con su
nombre en `confirm` (llama al servidor, pero sólo después de un "si" humano).
"""

import json

import httpx
import pytest
import respx
import yaml
from fastapi import FastAPI

from astromesh.api.routes import agents as agents_routes
from astromesh.runtime.engine import AgentRuntime
from tests.test_confirmacion_engine import _limpiar_pendientes, _PideLaTool  # noqa: F401

PIN = "https://93.184.216.34/mcp"
CONEXIONES = {"mcp_orrery": {"base_url": "https://orrery.example.com", "credential": "tok"}}


def _servidor_def(confirm: list[str] | None = None, **escritura) -> dict:
    t = {
        "type": "mcp",
        "name": "orrery",
        "connection": "mcp_orrery",
        "path": "/mcp",
        "auth": {"scheme": "bearer"},
        "tools": [
            {
                "name": "read_file",
                "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
                "writes": False,
            },
            {
                "name": "write_file",
                "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}},
                "writes": True,
                **escritura,
            },
        ],
    }
    if confirm is not None:
        t["confirm"] = confirm
    return t


def _agente(tool: dict) -> dict:
    return {
        "apiVersion": "astromesh/v1",
        "kind": "Agent",
        "metadata": {"name": "demo-agent", "version": "0.1.0"},
        "spec": {
            "identity": {"description": "demo"},
            "model": {"primary": {"source": "ollama", "model": "llama3"}},
            "prompts": {"system": "sos un agente"},
            "tools": [tool],
        },
    }


async def _runtime(tmp_path, tool: dict) -> AgentRuntime:
    config_dir = tmp_path / "config"
    (config_dir / "agents").mkdir(parents=True)
    (config_dir / "agents" / "demo-agent.agent.yaml").write_text(yaml.safe_dump(_agente(tool)))
    runtime = AgentRuntime(config_dir=str(config_dir))
    await runtime.bootstrap()
    return runtime


def _sse(m: dict, result: dict) -> httpx.Response:
    cuerpo = json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result})
    return httpx.Response(
        200, headers={"content-type": "text/event-stream"}, text=f"data: {cuerpo}\n\n"
    )


def _servidor(request: httpx.Request) -> httpx.Response:
    m = json.loads(request.content)
    if "id" not in m:
        return httpx.Response(202)
    if m["method"] == "initialize":
        return _sse(
            m,
            {
                "protocolVersion": m["params"]["protocolVersion"],
                "capabilities": {},
                "serverInfo": {"name": "s", "version": "0"},
            },
        )
    return _sse(m, {"content": [{"type": "text", "text": "escrito"}]})


def _tools_call(ruta) -> list[dict]:
    """Los `tools/call` que llegaron al servidor (sin `initialize` ni avisos)."""
    cuerpos = [json.loads(c.request.content) for c in ruta.calls]
    return [m for m in cuerpos if m.get("method") == "tools/call"]


@pytest.fixture
def dns_publico(monkeypatch):
    async def resolver(host, port):
        return [(2, 1, 6, "", ("93.184.216.34", 443))]

    monkeypatch.setattr("astromesh.tools.builtin._red._resolver", resolver)


class _ConCredenciales:
    """Runtime real; sólo inyecta las conexiones que el plano de control daría."""

    def __init__(self, runtime):
        self._rt = runtime

    async def run(self, agent_name, query, session_id, context=None, **kw):
        kw["connections"] = CONEXIONES
        return await self._rt.run(agent_name, query, session_id, context, **kw)


async def _dos_turnos(runtime, origen: str, llamadas_turno_2: int = 1):
    """Turno 1 pide la escritura; turno 2 dice "si" con `origen` y la repite."""
    agente = runtime._agents["demo-agent"]
    args = {"path": "src/main.rs"}
    patron_1 = _PideLaTool([("orrery_write_file", args)])
    patron_2 = _PideLaTool([("orrery_write_file", args)] * llamadas_turno_2)
    app = FastAPI()
    app.include_router(agents_routes.router, prefix="/v1")
    agents_routes.set_runtime(_ConCredenciales(runtime))
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as c:
            agente._pattern = patron_1
            r1 = await c.post(
                "/v1/agents/demo-agent/run",
                json={"query": "escribí main.rs", "session_id": "s1"},
            )
            agente._pattern = patron_2
            r2 = await c.post(
                "/v1/agents/demo-agent/run",
                json={"query": "si", "session_id": "s1", "origen": origen},
            )
    finally:
        agents_routes.set_runtime(None)
    assert r1.status_code == 200
    assert r2.status_code == 200
    return patron_1.observaciones, patron_2.observaciones


async def test_write_tool_in_confirm_loads_and_needs_confirmation(tmp_path):
    runtime = await _runtime(tmp_path, _servidor_def(confirm=["write_file"]))
    assert runtime._agent_errors.get("demo-agent") is None
    tools = runtime._agents["demo-agent"]._tools
    assert tools.get("orrery_write_file").needs_confirmation is True
    assert tools.get("orrery_read_file").needs_confirmation is False


async def test_write_tool_not_in_confirm_without_propose_is_error(tmp_path):
    runtime = await _runtime(tmp_path, _servidor_def(confirm=["read_file"]))
    assert "demo-agent" not in runtime._agents
    error = runtime._agent_errors["demo-agent"]
    assert "write_file" in error
    assert "writes" in error


async def test_write_tool_without_confirm_nor_propose_is_error(tmp_path):
    runtime = await _runtime(tmp_path, _servidor_def())
    assert "demo-agent" not in runtime._agents
    assert "write_file" in runtime._agent_errors["demo-agent"]


async def test_confirm_unknown_tool_is_error(tmp_path):
    runtime = await _runtime(tmp_path, _servidor_def(confirm=["write_file", "borrar_todo"]))
    assert "demo-agent" not in runtime._agents
    assert "borrar_todo" in runtime._agent_errors["demo-agent"]


async def test_confirm_on_mcp_does_not_warn_it_is_ignored(tmp_path, caplog):
    await _runtime(tmp_path, _servidor_def(confirm=["write_file"]))
    assert "se ignora, esa tool nunca va a pedir confirmación" not in caplog.text
    assert "que este runtime no lee" not in caplog.text


async def test_gated_mcp_call_rejected_then_runs_after_human_si(tmp_path, dns_publico):
    runtime = await _runtime(tmp_path, _servidor_def(confirm=["write_file"]))
    with respx.mock:
        ruta = respx.post(PIN).mock(side_effect=_servidor)
        obs_1, obs_2 = await _dos_turnos(runtime, "humano", llamadas_turno_2=2)
    assert "confirmacion_requerida" in str(obs_1[0])
    # El "si" habilita la llamada idéntica UNA vez: la repetición vuelve a pedir.
    assert "escrito" in str(obs_2[0])
    assert "confirmacion_requerida" in str(obs_2[1])
    llamadas = _tools_call(ruta)
    assert len(llamadas) == 1
    assert llamadas[0]["params"] == {"name": "write_file", "arguments": {"path": "src/main.rs"}}


async def test_agent_origin_cannot_confirm_mcp_call(tmp_path, dns_publico):
    runtime = await _runtime(tmp_path, _servidor_def(confirm=["write_file"]))
    with respx.mock:
        ruta = respx.post(PIN).mock(side_effect=_servidor)
        obs_1, obs_2 = await _dos_turnos(runtime, "agente")
    assert "confirmacion_requerida" in str(obs_1[0])
    assert "escrito" not in str(obs_2[0])
    assert _tools_call(ruta) == []


async def test_propose_mode_unchanged(tmp_path, dns_publico):
    runtime = await _runtime(tmp_path, _servidor_def(mode="propose"))
    assert runtime._agent_errors.get("demo-agent") is None
    tools = runtime._agents["demo-agent"]._tools
    assert tools.get("orrery_write_file").needs_confirmation is False
    propuestas: list[dict] = []
    with respx.mock:
        ruta = respx.route().mock(return_value=httpx.Response(500))
        r = await tools.execute(
            "orrery_write_file",
            {"path": "a"},
            {"connections": CONEXIONES, "propuestas": propuestas},
        )
    assert not ruta.called
    assert r["success"] is True
    assert len(propuestas) == 1
    assert propuestas[0]["tipo"] == "mcp"


async def test_propose_on_read_tool_is_still_error(tmp_path):
    t = _servidor_def(confirm=["write_file"])
    t["tools"][0]["mode"] = "propose"
    runtime = await _runtime(tmp_path, t)
    assert "demo-agent" not in runtime._agents
    assert "read_file" in runtime._agent_errors["demo-agent"]


async def test_failing_mcp_tool_emits_tool_result_not_ok(tmp_path, dns_publico):
    """Una tool que falla devuelve `success: False` en vez de levantar: el
    evento `tool_result` tiene que decir `ok: false`, no `true`."""
    runtime = await _runtime(tmp_path, _servidor_def(confirm=["write_file"]))
    agente = runtime._agents["demo-agent"]
    patron = _PideLaTool([("orrery_read_file", {"path": "no-existe"})])
    agente._pattern = patron
    eventos: list[dict] = []
    with respx.mock:
        respx.post(PIN).mock(return_value=httpx.Response(500, text="boom"))
        await agente.run("leé", "s1", connections=CONEXIONES, on_event=eventos.append)
    assert patron.observaciones[0]["success"] is False
    resultados = [e for e in eventos if e["type"] == "tool_result"]
    assert len(resultados) == 1
    assert resultados[0]["ok"] is False
