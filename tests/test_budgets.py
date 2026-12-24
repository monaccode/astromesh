"""`spec.budgets` y `loop_signals`: parsing, schema, enforcement y contrato REST."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from astromesh.api import ws
from astromesh.api.routes import agents as agents_route
from astromesh.api.usage import usage_from_trace
from astromesh.core import tokens
from astromesh.errors import AgentConfigError, AgentRunTimeout, BudgetExceededError
from astromesh.providers.base import CompletionResponse
from astromesh.runtime.budgets import (
    Budgets,
    BudgetTracker,
    LoopSignal,
    make_signal,
    merge_budgets,
    parse_budgets,
    record_loop_signal,
)
from astromesh.runtime.engine import AgentRuntime
from astromesh.runtime.uso_subagentes import UsoSubagentes

SCHEMA = json.loads(
    (Path(__file__).resolve().parents[1] / "vscode-extension/schemas/agent.schema.json").read_text()
)


@pytest.fixture(autouse=True)
def sin_litellm(monkeypatch):
    monkeypatch.setattr(tokens, "_litellm", lambda: None)


def _resp(content="", tool=None, entrada=60, salida=40, cost=0.01):
    llamadas = [{"id": "c1", "name": tool, "arguments": {}}] if tool else []
    return CompletionResponse(
        content=content,
        model="m",
        provider="p",
        usage={"input_tokens": entrada, "output_tokens": salida},
        latency_ms=1.0,
        cost=cost,
        tool_calls=llamadas,
    )


class Router:
    """Devuelve las respuestas en orden; la última se repite. Una excepción se levanta."""

    def __init__(self, *respuestas, demora=0.0):
        self.respuestas = list(respuestas)
        self.demora = demora
        self.llamadas = []

    async def route(self, messages, tools=None, **kwargs):
        self.llamadas.append({"messages": messages, "tools": tools, **kwargs})
        if self.demora:
            await asyncio.sleep(self.demora)
        r = self.respuestas.pop(0) if len(self.respuestas) > 1 else self.respuestas[0]
        if isinstance(r, BaseException):
            raise r
        return r


def _manifest(name="a", budgets=None, pattern="react", tools=None, **spec):
    body = {
        "identity": {"description": "demo"},
        "model": {"primary": {"source": "ollama", "model": "llama3"}},
        "prompts": {"system": "sos un agente"},
        "orchestration": {"pattern": pattern, "max_iterations": 5},
        **spec,
    }
    if budgets is not None:
        body["budgets"] = budgets
    if tools:
        body["tools"] = tools
    return {
        "apiVersion": "astromesh/v1",
        "kind": "Agent",
        "metadata": {"name": name, "version": "0.1.0"},
        "spec": body,
    }


async def _runtime(tmp_path, *manifests):
    directorio = tmp_path / "config" / "agents"
    directorio.mkdir(parents=True)
    for m in manifests:
        (directorio / f"{m['metadata']['name']}.agent.yaml").write_text(yaml.safe_dump(m))
    runtime = AgentRuntime(config_dir=str(tmp_path / "config"))
    await runtime.bootstrap()
    for m in manifests:
        assert m["metadata"]["name"] in runtime._agents, runtime._agent_errors
    return runtime


def _conectar(runtime, name, router, herramienta="buscar"):
    agente = runtime._agents[name]
    agente._routers = {"default": router}
    ejecuciones = []

    async def handler(**kwargs):
        ejecuciones.append(kwargs)
        return {"dato": 1}

    if herramienta:
        agente._tools.register_internal(
            herramienta, handler, "busca", {"type": "object", "properties": {}}
        )
    return ejecuciones


async def _correr(tmp_path, router, budgets=None, **run):
    runtime = await _runtime(tmp_path, _manifest(budgets=budgets))
    _conectar(runtime, "a", router)
    return await runtime.run("a", "hola", "s-budget", **run)


def _kinds(result):
    return [s["kind"] for s in result.get("loop_signals", [])]


def _spans(result, nombre):
    return [s for s in result["trace"]["spans"] if s["name"] == nombre]


# --- parsing, merge y schema -------------------------------------------------


def test_parse_valido_y_defaults():
    b = parse_budgets({"max_tokens": 10, "max_cost_usd": 1, "max_duration_s": 2.5})
    assert (b.max_tokens, b.max_cost_usd, b.max_duration_s) == (10, 1.0, 2.5)
    assert b.on_exceed == "stop_gracefully"
    assert not b.on_exceed_explicit
    assert parse_budgets(None) is None
    assert parse_budgets({}).active is False


INVALIDOS = [
    {"max_tokens": 0},
    {"max_tokens": -1},
    {"max_tokens": True},
    {"max_tokens": "10"},
    {"max_tokens": 1.5},
    {"max_cost_usd": 0},
    {"max_cost_usd": -0.1},
    {"max_cost_usd": "1"},
    {"max_duration_s": 0},
    {"max_duration_s": False},
    {"on_exceed": "retry"},
    {"max_steps": 3},
]


@pytest.mark.parametrize("raw", INVALIDOS)
def test_parse_rechaza_invalidos(raw):
    with pytest.raises(AgentConfigError):
        parse_budgets(raw)


@pytest.mark.parametrize("raw", [[], "x", 3])
def test_parse_rechaza_no_mapeos(raw):
    with pytest.raises(AgentConfigError):
        parse_budgets(raw)


@pytest.mark.parametrize("raw", [float("nan"), float("inf")])
def test_parse_rechaza_no_finitos(raw):
    with pytest.raises(AgentConfigError):
        parse_budgets({"max_duration_s": raw})


@pytest.mark.parametrize("raw", INVALIDOS)
def test_schema_rechaza_lo_mismo_que_el_parser(raw):
    jsonschema = pytest.importorskip("jsonschema")
    errores = list(
        jsonschema.Draft202012Validator(SCHEMA).iter_errors(_manifest("agente", budgets=raw))
    )
    assert errores


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"max_tokens": 1},
        {"max_cost_usd": 0.5, "max_duration_s": 30, "on_exceed": "summarize"},
        {"on_exceed": "fail"},
    ],
)
def test_schema_acepta_validos(raw):
    jsonschema = pytest.importorskip("jsonschema")
    errores = list(
        jsonschema.Draft202012Validator(SCHEMA).iter_errors(_manifest("agente", budgets=raw))
    )
    assert not errores
    parse_budgets(raw)


def test_merge_toma_el_minimo_y_el_on_exceed_declarado():
    spec = parse_budgets({"max_tokens": 100, "max_cost_usd": 1.0, "on_exceed": "fail"})
    m = merge_budgets(spec, {"max_tokens": 500, "max_cost_usd": 0.2, "max_duration_s": 9})
    assert (m.max_tokens, m.max_cost_usd, m.max_duration_s) == (100, 0.2, 9.0)
    assert m.on_exceed == "fail"
    assert merge_budgets(spec, {"on_exceed": "summarize"}).on_exceed == "summarize"
    assert merge_budgets(None, {"max_tokens": 5}).max_tokens == 5
    assert merge_budgets(spec, None) is spec
    assert merge_budgets(None, None) is None
    with pytest.raises(AgentConfigError):
        merge_budgets(spec, {"max_tokens": 0})


async def test_yaml_invalido_no_construye_el_agente(tmp_path):
    with pytest.raises(AssertionError, match="max_tokens"):
        await _runtime(tmp_path, _manifest(budgets={"max_tokens": 0}))


def test_uso_bajo_suma_solo_el_subarbol():
    uso = UsoSubagentes()
    span = {"attributes": {"input_tokens": 3, "output_tokens": 2, "cost": 0.5}}
    uso.registrar(("raiz", "hijo"), {"spans": [span]})
    uso.registrar(("otro",), {"spans": [span]})
    assert uso.uso_bajo("hijo") == (5, 0.5)
    assert uso.uso_bajo("nadie") == (0, 0.0)


def test_tracker_headroom_nunca_es_negativo():
    t = BudgetTracker(Budgets(max_tokens=10, max_cost_usd=1.0))
    t.add_usage({"input_tokens": 50, "output_tokens": 0}, 3.0)
    assert (t.headroom().max_tokens, t.headroom().max_cost_usd) == (0, 0.0)


# --- enforcement -------------------------------------------------------------


async def test_sin_budgets_la_respuesta_no_cambia(tmp_path):
    result = await _correr(tmp_path, Router(_resp("listo")))
    assert result["answer"] == "listo"
    assert "budget" not in result
    assert "loop_signals" not in result


async def test_dentro_del_presupuesto_informa_consumo(tmp_path):
    result = await _correr(tmp_path, Router(_resp("listo")), {"max_tokens": 1000})
    assert result["budget"]["exceeded"] is False
    assert result["budget"]["used"]["tokens"] == 100
    assert result["loop_signals"] == []
    root = _spans(result, "agent.run")[0]["attributes"]
    assert root["budget.exceeded"] is False
    assert root["budget.tokens_used"] == 100


@pytest.mark.parametrize(
    ("budgets", "nombre"),
    [({"max_tokens": 100}, "max_tokens"), ({"max_cost_usd": 0.01}, "max_cost_usd")],
)
async def test_corta_antes_de_la_llamada_siguiente(tmp_path, budgets, nombre):
    router = Router(_resp("voy a buscar", tool="buscar"), _resp("no llego"))
    result = await _correr(tmp_path, router, budgets)
    assert len(router.llamadas) == 1
    assert result["answer"] == "voy a buscar"
    assert result["budget"]["exceeded_by"] == nombre
    assert _kinds(result) == ["budget_exceeded", "stop"]
    assert result["steps"][0]["action"] == "buscar"
    assert result["steps"][0]["observation"] == {"dato": 1}
    root = _spans(result, "agent.run")[0]
    assert root["attributes"]["budget.exceeded"] is True
    assert [e["name"] for e in root["events"]] == ["loop_signal", "loop_signal"]


async def test_corte_antes_de_la_primera_llamada(tmp_path):
    router = Router(_resp("nunca"))
    runtime = await _runtime(tmp_path, _manifest(budgets={"max_duration_s": 0.01}))
    _conectar(runtime, "a", router)
    lenta = runtime._agents["a"]._memory.build_context

    async def build_context(*args, **kwargs):
        await asyncio.sleep(0.05)
        return await lenta(*args, **kwargs)

    runtime._agents["a"]._memory.build_context = build_context
    result = await runtime.run("a", "hola", "s-temprano")
    assert router.llamadas == []
    assert result["answer"].startswith("Run stopped: budget max_duration_s")
    assert result["steps"] == []
    assert result["propuestas"] == []


async def test_max_duration_cancela_la_llamada_en_vuelo(tmp_path):
    router = Router(_resp("tarde"), demora=5)
    result = await asyncio.wait_for(_correr(tmp_path, router, {"max_duration_s": 0.05}), timeout=2)
    assert result["budget"]["exceeded_by"] == "max_duration_s"
    assert _spans(result, "llm.complete")[0]["attributes"]["cancelled"] is True


async def test_timeout_de_orquestacion_que_vence_antes_sigue_siendo_504(tmp_path):
    runtime = await _runtime(tmp_path, _manifest(budgets={"max_duration_s": 30}))
    _conectar(runtime, "a", Router(_resp("tarde"), demora=5))
    runtime._agents["a"]._timeout_seconds = 0.05
    with pytest.raises(AgentRunTimeout):
        await runtime.run("a", "hola", "s-504")


async def test_presupuesto_de_tiempo_que_vence_antes_que_el_timeout(tmp_path):
    runtime = await _runtime(tmp_path, _manifest(budgets={"max_duration_s": 0.05}))
    _conectar(runtime, "a", Router(_resp("tarde"), demora=5))
    runtime._agents["a"]._timeout_seconds = 30
    result = await runtime.run("a", "hola", "s-budget-gana")
    assert result["budget"]["exceeded_by"] == "max_duration_s"


async def test_cancelacion_externa_se_propaga(tmp_path):
    tarea = asyncio.create_task(
        _correr(tmp_path, Router(_resp("x"), demora=5), {"max_duration_s": 30})
    )
    await asyncio.sleep(0.1)
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea


async def test_parallel_fan_out_no_escapa_como_exception_group(tmp_path):
    router = Router(_resp('["uno", "dos"]'), _resp("trabajo"))
    runtime = await _runtime(
        tmp_path, _manifest(budgets={"max_tokens": 100}, pattern="parallel_fan_out")
    )
    _conectar(runtime, "a", router)
    result = await runtime.run("a", "hola", "s-fan")
    assert result["budget"]["exceeded_by"] == "max_tokens"
    assert len(router.llamadas) == 1
    assert "phase_change" in _kinds(result)


async def test_summarize_hace_una_llamada_final_y_se_factura(tmp_path):
    router = Router(_resp("voy", tool="buscar"), _resp("resumen del avance"))
    result = await _correr(tmp_path, router, {"max_tokens": 100, "on_exceed": "summarize"})
    assert result["answer"] == "resumen del avance"
    assert router.llamadas[1]["tools"] is None
    assert "buscar -> " in router.llamadas[1]["messages"][0]["content"]
    assert result["loop_signals"][0]["metadata"]["summary"] == "ok"
    assert result["budget"]["used"]["tokens"] == 200
    assert usage_from_trace(result["trace"])["tokens_in"] == 120


async def test_summarize_cae_al_parcial_si_la_llamada_falla(tmp_path):
    router = Router(_resp("avance parcial", tool="buscar"), RuntimeError("caído"))
    result = await _correr(tmp_path, router, {"max_tokens": 100, "on_exceed": "summarize"})
    assert result["answer"] == "avance parcial"
    assert result["loop_signals"][0]["metadata"]["summary"] == "fallback"


async def test_summarize_sin_margen_no_llama_al_modelo(tmp_path):
    router = Router(_resp("tarde"), demora=5)
    runtime = await _runtime(
        tmp_path, _manifest(budgets={"max_duration_s": 30, "on_exceed": "summarize"})
    )
    _conectar(runtime, "a", router)
    agente = runtime._agents["a"]
    agente._timeout_seconds = 0.0001
    tracker = BudgetTracker(Budgets(max_duration_s=30))
    await asyncio.sleep(0.01)
    resumen = await agente._resumir_corte(
        make_signal("budget_exceeded", "x"),
        tracker=tracker,
        tracing=None,
        root_span=None,
        query="q",
        route_kwargs={},
        contados=0,
        uso={"input": 0, "output": 0},
    )
    assert resumen is None
    assert router.llamadas == []


async def test_fail_levanta_con_consumo_y_traza(tmp_path):
    router = Router(_resp("secreto parcial", tool="buscar"))
    with pytest.raises(BudgetExceededError) as info:
        await _correr(tmp_path, router, {"max_tokens": 100, "on_exceed": "fail"})
    error = info.value
    assert error.signal.budget_name == "max_tokens"
    assert error.payload()["used"]["tokens"] == 100
    assert usage_from_trace(error.trace)["tokens_out"] == 40
    root = next(s for s in error.trace["spans"] if s["name"] == "agent.run")
    assert [e["name"] for e in root["events"]] == ["loop_signal"]


async def test_fail_por_duracion(tmp_path):
    with pytest.raises(BudgetExceededError):
        await _correr(
            tmp_path,
            Router(_resp("x"), demora=5),
            {"max_duration_s": 0.05, "on_exceed": "fail"},
        )


@pytest.mark.parametrize("via", ["parametro", "context"])
async def test_override_del_tenant_aplica_sin_budgets_en_el_yaml(tmp_path, via):
    router = Router(_resp("voy", tool="buscar"), _resp("no llego"))
    override = {"max_tokens": 50}
    kwargs = (
        {"budgets_override": override}
        if via == "parametro"
        else {"context": {"_budgets_override": override}}
    )
    result = await _correr(tmp_path, router, None, **kwargs)
    assert result["budget"]["max_tokens"] == 50
    assert result["budget"]["exceeded"] is True


async def test_override_no_afloja_el_yaml(tmp_path):
    result = await _correr(
        tmp_path,
        Router(_resp("voy", tool="buscar"), _resp("no llego")),
        {"max_tokens": 100},
        budgets_override={"max_tokens": 10_000},
    )
    assert result["budget"]["max_tokens"] == 100
    assert result["budget"]["exceeded"]


async def test_override_invalido_falla_antes_de_correr(tmp_path):
    router = Router(_resp("x"))
    with pytest.raises(AgentConfigError):
        await _correr(tmp_path, router, None, budgets_override={"max_tokens": 0})
    assert router.llamadas == []


# --- sub-agentes -------------------------------------------------------------

DELEGAR = [{"type": "agent", "name": "sub", "agent": "hijo", "description": "delega"}]


async def _padre_e_hijo(tmp_path, padre_budgets, router_padre, router_hijo, hijo_budgets=None):
    runtime = await _runtime(
        tmp_path,
        _manifest("hijo", budgets=hijo_budgets),
        _manifest("padre", budgets=padre_budgets, tools=DELEGAR),
    )
    _conectar(runtime, "hijo", router_hijo)
    _conectar(runtime, "padre", router_padre, herramienta=None)
    return runtime


async def test_el_gasto_del_subagente_cuenta_y_hereda_el_techo(tmp_path):
    padre = Router(_resp("delego", tool="sub"), _resp("no llego"))
    hijo = Router(_resp("sigo", tool="buscar"))
    runtime = await _padre_e_hijo(tmp_path, {"max_tokens": 250}, padre, hijo)
    result = await runtime.run("padre", "hola", "s-sub")
    # El hijo hereda 150 de margen: hace dos llamadas y se corta.
    assert len(hijo.llamadas) == 2
    assert len(padre.llamadas) == 1
    assert result["budget"]["used"]["tokens"] == 300
    assert result["budget"]["exceeded_by"] == "max_tokens"


async def test_fail_del_presupuesto_de_un_hijo_es_fallo_de_la_tool(tmp_path):
    padre = Router(_resp("delego", tool="sub"), _resp("sigo yo"))
    hijo = Router(_resp("x", tool="buscar"))
    runtime = await _padre_e_hijo(
        tmp_path, None, padre, hijo, hijo_budgets={"max_tokens": 1, "on_exceed": "fail"}
    )
    result = await runtime.run("padre", "hola", "s-hijo-fail")
    assert result["answer"] == "sigo yo"
    assert "budget max_tokens exceeded" in str(result["steps"][0].observation)


async def test_la_herencia_no_se_filtra_a_la_corrida_siguiente(tmp_path):
    runtime = await _runtime(tmp_path, _manifest(budgets={"max_tokens": 1000}))
    _conectar(runtime, "a", Router(_resp("ok")))
    await runtime.run("a", "hola", "s1")
    result = await runtime.run("a", "hola", "s2", budgets_override={"max_tokens": 5000})
    assert result["budget"]["max_tokens"] == 1000


# --- loop_signals ------------------------------------------------------------


def test_record_loop_signal_fuera_de_una_corrida():
    assert record_loop_signal("stop", "x") is None
    with pytest.raises(ValueError, match="no es válido"):
        record_loop_signal("otra", "x")


async def test_signals_del_llamador_y_max_iterations(tmp_path):
    runtime = await _runtime(tmp_path, _manifest())
    _conectar(runtime, "a", Router(_resp("", tool="buscar")))
    agente = runtime._agents["a"]
    original = agente._tools.get("buscar").handler

    async def handler(**kwargs):
        record_loop_signal("phase_change", "fase 2", fase=2)
        return await original(**kwargs)

    agente._tools.get("buscar").handler = handler
    result = await runtime.run("a", "hola", "s-sig")
    assert set(_kinds(result)) == {"phase_change", "stop"}
    assert result["loop_signals"][0]["metadata"] == {"fase": 2}


async def test_pause_for_approval(tmp_path, monkeypatch):
    from astromesh.runtime import engine

    runtime = await _runtime(tmp_path, _manifest())
    _conectar(runtime, "a", Router(_resp("", tool="buscar"), _resp("¿confirmás?")))
    monkeypatch.setattr(
        type(runtime._agents["a"]._tools.get("buscar")),
        "needs_confirmation",
        property(lambda self: True),
    )
    monkeypatch.setattr(engine, "gate", lambda *a: {"confirmacion_requerida": True})
    result = await runtime.run("a", "hola", "s-pause")
    assert _kinds(result) == ["pause_for_approval"]
    assert result["loop_signals"][0]["metadata"] == {"tool": "buscar"}


# --- REST y WebSocket --------------------------------------------------------


def _senal():
    return LoopSignal("budget_exceeded", "budget max_tokens exceeded", "max_tokens", 1, 2)


def _doble(monkeypatch, modulo, **run):
    rt = MagicMock()
    rt.run = AsyncMock(**run)
    rt.has_chain = lambda _: False
    monkeypatch.setattr(modulo, "_runtime", rt)
    return rt


async def test_rest_devuelve_budget_y_signals_y_pasa_el_override(client, monkeypatch):
    rt = _doble(
        monkeypatch,
        agents_route,
        return_value={
            "answer": "a",
            "budget": {"exceeded": True},
            "loop_signals": [{"kind": "stop", "reason": "r"}],
        },
    )
    resp = await client.post(
        "/v1/agents/a/run",
        json={
            "query": "q",
            "context": {"_budgets_override": {"max_tokens": 5}, "_provider_override": {}},
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["budget"] == {"exceeded": True}
    assert resp.json()["loop_signals"] == [{"kind": "stop", "reason": "r"}]
    assert rt.run.await_args.args[3] == {"_budgets_override": {"max_tokens": 5}}


async def test_rest_defaults_retrocompatibles(client, monkeypatch):
    _doble(monkeypatch, agents_route, return_value={"answer": "a"})
    cuerpo = (await client.post("/v1/agents/a/run", json={"query": "q"})).json()
    assert cuerpo["budget"] is None
    assert cuerpo["loop_signals"] == []


@pytest.mark.parametrize("override", [{"max_tokens": 0}, "mucho", {"tope": 1}])
async def test_rest_override_invalido_es_400(client, monkeypatch, override):
    rt = _doble(monkeypatch, agents_route, return_value={"answer": "a"})
    resp = await client.post(
        "/v1/agents/a/run", json={"query": "q", "context": {"_budgets_override": override}}
    )
    assert resp.status_code == 400
    rt.run.assert_not_awaited()


async def test_rest_override_con_cadena_es_400(client, monkeypatch):
    from astromesh.api.main import app

    rt = _doble(monkeypatch, agents_route, return_value={"answer": "a"})
    rt.has_chain = lambda _: True
    monkeypatch.setattr(app.state, "workflow_engine", MagicMock(), raising=False)
    resp = await client.post(
        "/v1/agents/a/run",
        json={"query": "q", "context": {"_budgets_override": {"max_tokens": 5}}},
    )
    assert resp.status_code == 400
    assert "spec.chain" in resp.json()["detail"]


async def test_rest_budget_exceeded_es_422(client, monkeypatch):
    error = BudgetExceededError("a", _senal(), used={"tokens": 2}, trace={"spans": []})
    _doble(monkeypatch, agents_route, side_effect=error)
    resp = await client.post("/v1/agents/a/run", json={"query": "q"})
    assert resp.status_code == 422
    detalle = resp.json()["detail"]
    assert detalle["error"] == "budget_exceeded"
    assert detalle["budget_name"] == "max_tokens"
    assert detalle["used"] == {"tokens": 2}


@pytest.mark.parametrize(
    ("run", "esperado"),
    [
        (
            {"side_effect": BudgetExceededError("a", _senal())},
            {"type": "error", "error": "budget_exceeded"},
        ),
        (
            {"return_value": {"answer": "a", "budget": {"exceeded": False}}},
            {"type": "done", "budget": {"exceeded": False}, "loop_signals": []},
        ),
    ],
)
def test_ws_propaga_budget(monkeypatch, run, esperado):
    app = FastAPI()
    app.include_router(ws.router, prefix="/v1")
    _doble(monkeypatch, ws, **run)
    with TestClient(app).websocket_connect("/v1/ws/agent/a?session_id=s") as sock:
        sock.send_json({"query": "q"})
        sock.receive_json()  # status
        evento = sock.receive_json()
    assert {k: evento[k] for k in esperado} == esperado
