"""La ruta /run devuelve la answer de A más el bloque `chain`."""

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

BASE = """
apiVersion: astromesh/v1
kind: Agent
metadata:
  name: {nombre}
spec:
  identity:
    description: "agente {nombre}"
  model:
    primary:
      provider: ollama
      model: "test"
      endpoint: "http://localhost:11434"
  prompts:
    system: "hola"
  orchestration:
    pattern: react
{extra}"""

CHAIN_A = """  output_schema:
    score: {type: integer}
  chain:
    on_complete:
      - agent: b
        when: "{{ output.data.score > 7 }}"
      - agent: c
"""


@pytest.fixture
def config_dir(tmp_path):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "a.agent.yaml").write_text(BASE.format(nombre="a", extra=CHAIN_A), encoding="utf-8")
    for nombre in ("b", "c", "solo"):
        (agents / f"{nombre}.agent.yaml").write_text(
            BASE.format(nombre=nombre, extra=""), encoding="utf-8"
        )
    return tmp_path


@pytest.fixture
async def client(config_dir, monkeypatch):
    monkeypatch.setenv("ASTROMESH_CONFIG_DIR", str(config_dir))
    monkeypatch.delenv("ASTROMESH_SKIP_RUNTIME", raising=False)
    from astromesh.api.main import app
    from astromesh.api.routes import agents as agents_route

    monkeypatch.setattr(agents_route, "_runtime", None)

    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            c.app_state = app.state
            yield c


def _hacer_execute(respuesta):
    async def execute(query, context, model_fn, tool_fn, tools, max_iterations=10):
        return {"answer": respuesta, "steps": []}

    return execute


def _falsificar_agentes(client, respuestas):
    """Hace que cada agente devuelva la respuesta indicada, sin tocar providers."""
    runtime = client.app_state.workflow_engine._runtime
    for nombre, agente in runtime._agents.items():
        if nombre in respuestas:
            agente._pattern.execute = _hacer_execute(respuestas[nombre])


async def test_cadena_dispara_y_devuelve_links(client):
    _falsificar_agentes(
        client,
        {
            "a": 'Calificado.\n```json\n{"score": 9}\n```',
            "b": "mail enviado",
            "c": "registrado en crm",
        },
    )

    resp = await client.post("/v1/agents/a/run", json={"query": "un lead", "session_id": "s1"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["answer"].startswith("Calificado."), "la answer debe ser la de A"
    assert body["data"] == {"score": 9}
    assert body["chain"]["status"] == "completed"

    por_agente = {link["agent"]: link for link in body["chain"]["links"]}
    assert por_agente["b"]["status"] == "success"
    assert por_agente["b"]["answer"] == "mail enviado"
    assert por_agente["c"]["status"] == "success"


async def test_condicion_falsa_deja_el_eslabon_skipped(client):
    _falsificar_agentes(
        client,
        {
            "a": 'Flojo.\n```json\n{"score": 2}\n```',
            "b": "mail enviado",
            "c": "registrado en crm",
        },
    )

    resp = await client.post("/v1/agents/a/run", json={"query": "un lead", "session_id": "s1"})

    body = resp.json()
    por_agente = {link["agent"]: link for link in body["chain"]["links"]}
    assert por_agente["b"]["status"] == "skipped"
    assert por_agente["b"]["reason"] == "condition_false"
    assert por_agente["c"]["status"] == "success", "un eslabón sin `when` dispara igual"


async def test_agente_sin_cadena_no_gana_el_bloque(client):
    """Guarda de regresión: la forma de hoy no cambia para quien no opta."""
    _falsificar_agentes(client, {"solo": "respuesta simple"})

    resp = await client.post("/v1/agents/solo/run", json={"query": "hola", "session_id": "s1"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["answer"] == "respuesta simple"
    assert body["chain"] is None
    assert body["data"] is None


async def test_grafo_de_la_cadena(client):
    resp = await client.get("/v1/agents/a/chain")

    assert resp.status_code == 200
    grafo = resp.json()
    assert grafo["agent"] == "a"
    assert grafo["mode"] == "sequential"
    assert [link["agent"] for link in grafo["links"]] == ["b", "c"]


async def test_grafo_404_si_no_hay_cadena(client):
    resp = await client.get("/v1/agents/solo/chain")
    assert resp.status_code == 404


async def test_grafo_404_si_no_existe_el_agente(client):
    resp = await client.get("/v1/agents/fantasma/chain")
    assert resp.status_code == 404


CHAIN_BLOQUEO = """  chain:
    on_complete:
      - agent: b
        retry: {max_attempts: 3, backoff: fixed, initial_delay_seconds: 0}
        on_error: a__c
      - agent: c
"""


@pytest.fixture
async def client_bloqueo(tmp_path, monkeypatch):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "a.agent.yaml").write_text(
        BASE.format(nombre="a", extra=CHAIN_BLOQUEO), encoding="utf-8"
    )
    for nombre in ("b", "c"):
        (agents / f"{nombre}.agent.yaml").write_text(
            BASE.format(nombre=nombre, extra=""), encoding="utf-8"
        )
    monkeypatch.setenv("ASTROMESH_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("ASTROMESH_SKIP_RUNTIME", raising=False)
    from astromesh.api.main import app
    from astromesh.api.routes import agents as agents_route

    monkeypatch.setattr(agents_route, "_runtime", None)
    transport = ASGITransport(app=app)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://test") as c:
        c.app_state = app.state
        yield c


async def test_un_bloqueo_en_un_eslabon_no_se_reintenta_ni_va_a_on_error(client_bloqueo):
    from astromesh.errors import ProviderBlockedError

    runtime = client_bloqueo.app_state.workflow_engine._runtime
    llamadas = {"b": 0, "c": 0}

    async def bloquea(query, context, model_fn, tool_fn, tools, max_iterations=10):
        llamadas["b"] += 1
        raise ProviderBlockedError("Shockfront blocked the request", rule="pii.input", hint="h")

    async def c_corre(query, context, model_fn, tool_fn, tools, max_iterations=10):
        llamadas["c"] += 1
        return {"answer": "c", "steps": []}

    runtime._agents["a"]._pattern.execute = _hacer_execute("a")
    runtime._agents["b"]._pattern.execute = bloquea
    runtime._agents["c"]._pattern.execute = c_corre

    resp = await client_bloqueo.post("/v1/agents/a/run", json={"query": "q", "session_id": "s1"})

    assert resp.status_code == 403
    assert resp.json()["detail"]["rule"] == "pii.input"
    assert llamadas == {"b": 1, "c": 0}


# --- BYOK en cadenas: la llave del cliente no se guarda en el workflow ---

BYOK = {"X-Astromesh-Provider-Name": "openai", "X-Astromesh-Provider-Key": "sk-secreta-123"}


def _runs_guardados(client):
    return list(client.app_state.workflow_engine._store._runs.values())


async def test_cadena_con_byok_se_rechaza_con_400_sin_guardar_run(client):
    _falsificar_agentes(client, {"a": "x", "b": "y", "c": "z"})

    resp = await client.post(
        "/v1/agents/a/run", json={"query": "un lead", "session_id": "s1"}, headers=BYOK
    )

    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"] == "provider_override_not_allowed"
    assert "chain" in detail["message"]
    assert "sk-secreta-123" not in resp.text
    assert _runs_guardados(client) == [], "no se debe crear ningún run"


async def test_run_de_cadena_no_persiste_claves_internas(client):
    _falsificar_agentes(
        client,
        {"a": 'Ok.\n```json\n{"score": 9}\n```', "b": "mail", "c": "crm"},
    )

    resp = await client.post(
        "/v1/agents/a/run",
        json={"query": "un lead", "session_id": "s1", "context": {"canal": "web"}},
    )

    assert resp.status_code == 200
    runs = _runs_guardados(client)
    assert len(runs) == 1
    contexto = runs[0].context["trigger"]["context"]
    assert contexto == {"canal": "web"}
    assert not any(k.startswith("_") for k in contexto)

    detalle = await client.get(f"/v1/workflows/runs/{runs[0].run_id}")
    assert detalle.status_code == 200
    assert "_provider_override" not in detalle.text


async def test_cadena_reenvia_connections_y_no_las_persiste(client):
    """La clave del tenant llega a cada paso y no queda en el run guardado."""
    _falsificar_agentes(
        client,
        {"a": 'Ok.\n```json\n{"score": 9}\n```', "b": "mail", "c": "crm"},
    )
    runtime = client.app_state.workflow_engine._runtime
    visto: list = []
    original = runtime.run

    async def run_espia(*args, **kwargs):
        visto.append(kwargs.get("connections"))
        return await original(*args, **kwargs)

    runtime.run = run_espia
    secreto = "sf_tenant_no_guardar"
    try:
        resp = await client.post(
            "/v1/agents/a/run",
            json={
                "query": "un lead",
                "session_id": "s1",
                "connections": {"shockfront": {"api_key": secreto}},
            },
        )
    finally:
        runtime.run = original

    assert resp.status_code == 200
    assert visto
    assert all(item == {"shockfront": {"api_key": secreto}} for item in visto)
    runs = _runs_guardados(client)
    assert len(runs) == 1
    detalle = await client.get(f"/v1/workflows/runs/{runs[0].run_id}")
    assert detalle.status_code == 200
    assert secreto not in detalle.text
    assert secreto not in resp.text


async def test_engine_no_persiste_provider_override_aunque_lo_reciba(client):
    """Defensa en profundidad: aunque un caller futuro lo meta en el trigger, no se guarda."""
    from astromesh.chain.compiler import chain_workflow_name

    _falsificar_agentes(
        client,
        {"a": 'Ok.\n```json\n{"score": 9}\n```', "b": "mail", "c": "crm"},
    )
    engine = client.app_state.workflow_engine

    result = await engine.run(
        chain_workflow_name("a"),
        trigger={
            "query": "un lead",
            "session_id": "s1",
            "context": {
                "canal": "web",
                "_provider_override": {"name": "openai", "key": "sk-secreta-123"},
            },
        },
    )

    guardado = await engine._store.load(result.run_id)
    assert "_provider_override" not in guardado.context["trigger"]["context"]
    detalle = await client.get(f"/v1/workflows/runs/{result.run_id}")
    assert "sk-secreta-123" not in detalle.text


async def test_agente_sin_cadena_acepta_byok(client):
    """Un agente común (ni cadena ni shockfront) sigue aceptando el override por request."""
    from astromesh.api.routes import agents as agents_route

    visto = {}

    async def run_falso(agent_name, query, session_id, context, **kwargs):
        visto["context"] = context
        return {"answer": "ok", "steps": []}

    runtime = agents_route._runtime
    original = runtime.run
    runtime.run = run_falso
    try:
        resp = await client.post(
            "/v1/agents/solo/run", json={"query": "hola", "session_id": "s1"}, headers=BYOK
        )
    finally:
        runtime.run = original

    assert resp.status_code == 200
    assert visto["context"]["_provider_override"] == {
        "name": "openai",
        "key": "sk-secreta-123",
    }
    assert _runs_guardados(client) == []
