"""El WebSocket lleva `connections` por mensaje y reporta el pendiente en `done`."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from astromesh.api.ws import router, set_runtime
from astromesh.runtime.confirmacion import huella
from astromesh.runtime.engine import _PENDIENTES

SECRETO = "sk-super-secreto-123"


@pytest.fixture
def mock_runtime():
    rt = MagicMock()
    rt.run = AsyncMock(return_value={"answer": "ok", "steps": [], "trace": {}})
    return rt


@pytest.fixture
def client(mock_runtime):
    app = FastAPI()
    app.include_router(router, prefix="/v1")
    set_runtime(mock_runtime)
    yield TestClient(app)
    set_runtime(None)
    _PENDIENTES.cerrar("s-ws")


def _drain(ws):
    out = []
    for _ in range(50):
        event = ws.receive_json()
        out.append(event)
        if event["type"] in ("done", "error"):
            return out
    raise AssertionError(out)


def test_ws_connections_reach_the_run(client, mock_runtime):
    conns = {"praxis": {"token": SECRETO}}
    with client.websocket_connect("/v1/ws/agent/demo?session_id=s-ws") as ws:
        ws.send_json({"query": "hola", "connections": conns})
        _drain(ws)
    assert mock_runtime.run.await_args.kwargs["connections"] == conns


def test_ws_connections_not_echoed_or_traced(client, mock_runtime, caplog):
    caplog.set_level(logging.DEBUG)
    with client.websocket_connect("/v1/ws/agent/demo?session_id=s-ws") as ws:
        ws.send_json({"query": "hola", "connections": {"praxis": {"token": SECRETO}}})
        events = _drain(ws)
    assert SECRETO not in repr(events)
    assert "connections" not in events[-1]
    assert SECRETO not in caplog.text


def test_ws_invalid_connections_is_error_without_run(client, mock_runtime, caplog):
    with client.websocket_connect("/v1/ws/agent/demo?session_id=s-ws") as ws:
        ws.send_json({"query": "hola", "connections": SECRETO})
        events = _drain(ws)
        # La conexión sigue viva.
        ws.send_json({"query": "otra"})
        assert _drain(ws)[-1]["type"] == "done"
    assert events[-1]["type"] == "error"
    assert SECRETO not in repr(events)
    assert mock_runtime.run.await_count == 1


def test_done_has_pendiente_after_gated_call(client, mock_runtime):
    args = {"cantidad": 2}

    async def run(agent, query, session_id, **kw):
        _PENDIENTES.registrar(session_id, "crear_pedido", huella("crear_pedido", args), args)
        return {"answer": "confirmá", "steps": [], "trace": {}}

    mock_runtime.run = AsyncMock(side_effect=run)
    with client.websocket_connect("/v1/ws/agent/demo?session_id=s-ws") as ws:
        ws.send_json({"query": "pedime dos"})
        done = _drain(ws)[-1]
    assert done["pendiente"] == {"tool": "crear_pedido", "argumentos": args}
    # Leer no consume.
    assert _PENDIENTES.pendiente("s-ws") is not None


def test_done_pendiente_null_after_confirmed_run(client, mock_runtime):
    args = {"cantidad": 2}
    _PENDIENTES.registrar("s-ws", "crear_pedido", huella("crear_pedido", args), args)

    async def run(agent, query, session_id, **kw):
        # La corrida confirma, ejecuta (consume) y cierra.
        _PENDIENTES.habilitar(session_id, query)
        _PENDIENTES.cerrar_si_confirmado(session_id)
        return {"answer": "hecho", "steps": [], "trace": {}}

    mock_runtime.run = AsyncMock(side_effect=run)
    with client.websocket_connect("/v1/ws/agent/demo?session_id=s-ws") as ws:
        ws.send_json({"query": "si", "origen": "humano"})
        done = _drain(ws)[-1]
    assert done["type"] == "done"
    assert done["pendiente"] is None
