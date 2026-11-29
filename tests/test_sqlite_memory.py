"""Memoria conversacional `backend: sqlite`, de punta a punta.

El caso que la motiva: la compuerta de confirmación corre una llamada sólo si el
modelo la vuelve a pedir, idéntica, en el turno del "si". Sin historial el modelo
ve sólo "si" y no tiene qué repetir; un runtime local (Orrery) no tiene Redis.
Acá el "modelo" es Ollama simulado con respx detrás del provider real, el patrón
es el ReAct real, y sólo repite la escritura si el turno anterior le llega.
"""

import json

import httpx
import pytest
import respx
import yaml

from astromesh.errors import AgentConfigError
from astromesh.memory import factory
from astromesh.memory.factory import build_conversation_backend, close_conversation_backends
from astromesh.runtime.engine import AgentRuntime
from tests.test_confirmacion_engine import _limpiar_pendientes  # noqa: F401
from tests.test_mcp_confirm import (  # noqa: F401
    CONEXIONES,
    PIN,
    _servidor,
    _servidor_def,
    _tools_call,
    dns_publico,
)

pytest.importorskip("aiosqlite")

OLLAMA = "http://localhost:11434/api/chat"
ARGS = {"path": "src/main.rs"}


@pytest.fixture(autouse=True)
async def _sin_backends_compartidos():
    yield
    await close_conversation_backends()
    factory._SQLITE.clear()


def test_factory_builds_sqlite_backend(tmp_path):
    db = tmp_path / "sub" / "memory.db"
    be = build_conversation_backend({"backend": "sqlite", "connection": {"path": str(db)}})
    assert type(be).__name__ == "SQLiteConversationBackend"
    # Un backend por archivo: dos agentes que lo declaran comparten la conexión.
    otro = build_conversation_backend({"backend": "sqlite", "connection": {"path": str(db)}})
    assert otro is be


def test_factory_sqlite_without_path_is_config_error():
    with pytest.raises(AgentConfigError, match=r"connection\.path"):
        build_conversation_backend({"backend": "sqlite", "connection": {}})


def test_factory_sqlite_without_extra_names_it(monkeypatch, tmp_path):
    import importlib

    real = importlib.import_module

    def sin_aiosqlite(name, *a, **kw):
        if name == "astromesh.memory.backends.sqlite_conv":
            raise ImportError("No module named 'aiosqlite'")
        return real(name, *a, **kw)

    monkeypatch.setattr(factory.importlib, "import_module", sin_aiosqlite)
    with pytest.raises(AgentConfigError, match=r"pip install 'astromesh\[sqlite\]'"):
        build_conversation_backend(
            {"backend": "sqlite", "connection": {"path": str(tmp_path / "m.db")}}
        )


def test_factory_sqlite_warns_ttl_is_ignored(tmp_path, caplog):
    build_conversation_backend(
        {"backend": "sqlite", "connection": {"path": str(tmp_path / "m.db")}, "ttl": 60}
    )
    assert "ignora `ttl`" in caplog.text


async def test_backend_opens_lazily_closes_and_reopens(tmp_path):
    from datetime import datetime

    from astromesh.core.memory import ConversationTurn

    db = tmp_path / "nuevo" / "memory.db"
    be = build_conversation_backend({"backend": "sqlite", "connection": {"path": str(db)}})
    # Sin initialize(): el MemoryManager no lo llama en el conversacional.
    await be.save_turn(
        "s1", ConversationTurn(role="user", content="hola", timestamp=datetime.now())
    )
    await be.close()
    assert db.exists()
    historial = await be.get_history("s1")
    assert [t.content for t in historial] == ["hola"]
    assert await be.get_history("otra") == []


def _agente(db_path) -> dict:
    return {
        "apiVersion": "astromesh/v1",
        "kind": "Agent",
        "metadata": {"name": "demo-agent", "version": "0.1.0"},
        "spec": {
            "identity": {"description": "demo"},
            "model": {
                "primary": {
                    "source": "ollama",
                    "model": "llama3.1:8b",
                    "endpoint": "http://localhost:11434",
                }
            },
            "prompts": {"system": "sos un agente"},
            "orchestration": {"pattern": "react", "max_iterations": 4},
            "tools": [_servidor_def(confirm=["write_file"])],
            "memory": {
                "conversational": {"backend": "sqlite", "connection": {"path": str(db_path)}}
            },
        },
    }


async def _runtime(tmp_path) -> AgentRuntime:
    config_dir = tmp_path / "config"
    (config_dir / "agents").mkdir(parents=True)
    (config_dir / "agents" / "demo-agent.agent.yaml").write_text(
        yaml.safe_dump(_agente(tmp_path / ".orrery" / "memory.db"))
    )
    runtime = AgentRuntime(config_dir=str(config_dir))
    await runtime.bootstrap()
    assert runtime._agent_errors.get("demo-agent") is None
    return runtime


def _respuesta(content: str = "", tool_calls: list | None = None) -> httpx.Response:
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return httpx.Response(200, json={"message": message, "done": True})


class _OllamaQueRecuerda:
    """Un Ollama de mentira: repite la escritura en el "si" SÓLO si ve el turno anterior."""

    def __init__(self):
        self.pedidos: list[list[dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        messages = json.loads(request.content)["messages"]
        self.pedidos.append(messages)
        ultimo = messages[-1]
        if ultimo["role"] == "tool":
            if "confirmacion_requerida" in ultimo["content"]:
                return _respuesta("Para escribir src/main.rs necesito tu confirmación.")
            return _respuesta("Listo, escribí src/main.rs.")
        if ultimo["content"] == "si":
            anteriores = " ".join(str(m.get("content", "")) for m in messages[:-1])
            if "src/main.rs" not in anteriores:
                return _respuesta("No sé qué querés confirmar.")
        # Forma nativa de Ollama, sin `id` (las builds viejas no lo mandan).
        return _respuesta(
            tool_calls=[{"function": {"index": 0, "name": "orrery_write_file", "arguments": ARGS}}]
        )


@pytest.mark.usefixtures("dns_publico")
async def test_sqlite_memory_carries_the_turn_and_si_runs_gated_call_once(tmp_path):
    runtime = await _runtime(tmp_path)
    modelo = _OllamaQueRecuerda()
    with respx.mock:
        respx.post(OLLAMA).mock(side_effect=modelo)
        mcp = respx.post(PIN).mock(side_effect=_servidor)
        r1 = await runtime.run(
            "demo-agent", "escribí main.rs", "s1", connections=CONEXIONES, desde_humano=True
        )
        assert _tools_call(mcp) == []
        assert "confirmación" in r1["answer"]

        r2 = await runtime.run("demo-agent", "si", "s1", connections=CONEXIONES, desde_humano=True)

    # El turno 1 llegó al modelo en el turno 2, leído del archivo sqlite.
    pedido_del_si = next(p for p in modelo.pedidos if p[-1]["content"] == "si")
    textos = [m["content"] for m in pedido_del_si]
    assert "escribí main.rs" in textos
    assert any("necesito tu confirmación" in t for t in textos)
    # Y la llamada confirmada corrió UNA vez.
    llamadas = _tools_call(mcp)
    assert len(llamadas) == 1
    assert llamadas[0]["params"] == {"name": "write_file", "arguments": ARGS}
    assert "Listo" in r2["answer"]
    # El eco de la tool_call a Ollama lleva los argumentos como objeto.
    eco = [m for p in modelo.pedidos for m in p if m.get("tool_calls")]
    assert eco
    assert all(isinstance(tc["function"]["arguments"], dict) for m in eco for tc in m["tool_calls"])
    await runtime.aclose()
    assert (tmp_path / ".orrery" / "memory.db").exists()


@pytest.mark.usefixtures("dns_publico")
async def test_without_memory_the_si_has_nothing_to_confirm(tmp_path):
    """El control: misma corrida sin memoria, el "si" no corre nada."""
    runtime = await _runtime(tmp_path)
    runtime._agents["demo-agent"]._memory._conversation = None
    with respx.mock:
        respx.post(OLLAMA).mock(side_effect=_OllamaQueRecuerda())
        mcp = respx.post(PIN).mock(side_effect=_servidor)
        await runtime.run("demo-agent", "escribí main.rs", "s1", connections=CONEXIONES)
        r2 = await runtime.run("demo-agent", "si", "s1", connections=CONEXIONES)
    assert _tools_call(mcp) == []
    assert "No sé" in r2["answer"]
