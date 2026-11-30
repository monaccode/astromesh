# tests/test_workflow_api.py
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from astromesh.api.routes.workflows import router, set_workflow_engine
from astromesh.workflow.models import StepResult, StepStatus, WorkflowRunResult


def _make_app():
    app = FastAPI()
    app.include_router(router, prefix="/v1")
    return app


@pytest.fixture
def mock_engine():
    engine = MagicMock()
    engine.list_workflows.return_value = ["wf-alpha", "wf-beta"]
    engine.get_workflow.return_value = MagicMock(
        name="wf-alpha",
        version="0.1.0",
        namespace="default",
        description="Test workflow",
        trigger="api",
        timeout_seconds=300,
        steps=[MagicMock(name="s1", step_type=MagicMock(value="agent"))],
    )
    engine.run = AsyncMock(
        return_value=WorkflowRunResult(
            workflow_name="wf-alpha",
            status="completed",
            steps={"s1": StepResult(name="s1", status=StepStatus.SUCCESS, output={"answer": "ok"})},
            output={"answer": "ok"},
            trace={"trace_id": "abc123", "spans": []},
            duration_ms=150.0,
        )
    )
    return engine


class TestWorkflowAPI:
    async def test_list_workflows(self, mock_engine):
        set_workflow_engine(mock_engine)
        app = _make_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/v1/workflows/")
        assert resp.status_code == 200
        data = resp.json()
        assert "wf-alpha" in data["workflows"]

    async def test_get_workflow(self, mock_engine):
        set_workflow_engine(mock_engine)
        app = _make_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/v1/workflows/wf-alpha")
        assert resp.status_code == 200

    async def test_get_workflow_not_found(self, mock_engine):
        mock_engine.get_workflow.return_value = None
        set_workflow_engine(mock_engine)
        app = _make_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/v1/workflows/nonexistent")
        assert resp.status_code == 404

    async def test_run_workflow(self, mock_engine):
        set_workflow_engine(mock_engine)
        app = _make_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.post("/v1/workflows/wf-alpha/run", json={"query": "hello"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "completed"
        assert data["workflow_name"] == "wf-alpha"

    async def test_run_workflow_not_found(self, mock_engine):
        mock_engine.run = AsyncMock(side_effect=ValueError("Workflow 'ghost' not found"))
        set_workflow_engine(mock_engine)
        app = _make_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.post("/v1/workflows/ghost/run", json={"query": "hi"})
        assert resp.status_code == 404

    async def test_run_workflow_no_engine(self):
        set_workflow_engine(None)
        app = _make_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.post("/v1/workflows/any/run", json={"query": "hi"})
        assert resp.status_code == 503


async def test_run_workflow_timeout_devuelve_504(mock_engine):
    from astromesh.errors import AgentRunTimeout

    mock_engine.run = AsyncMock(side_effect=AgentRunTimeout("a", 60))
    set_workflow_engine(mock_engine)
    async with AsyncClient(transport=ASGITransport(app=_make_app()), base_url="http://test") as ac:
        resp = await ac.post("/v1/workflows/wf-alpha/run", json={"query": "hi"})
    assert resp.status_code == 504
    assert resp.json()["detail"] == {"error": "timeout", "agent": "a", "timeout_seconds": 60}


async def test_run_workflow_bloqueado_devuelve_403_con_rule(mock_engine):
    from astromesh.errors import ProviderBlockedError

    mock_engine.run = AsyncMock(side_effect=ProviderBlockedError("blocked", rule="pii.input"))
    set_workflow_engine(mock_engine)
    async with AsyncClient(transport=ASGITransport(app=_make_app()), base_url="http://test") as ac:
        resp = await ac.post("/v1/workflows/wf-alpha/run", json={"query": "hi"})
    assert resp.status_code == 403
    assert resp.json()["detail"]["error"] == "model_provider_blocked"
    assert resp.json()["detail"]["rule"] == "pii.input"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("resume", "/v1/workflows/runs/r1/resume", {"payload": {}}),
        ("approve", "/v1/workflows/runs/r1/approve", {"approver": "ana"}),
        ("reject", "/v1/workflows/runs/r1/reject", {"approver": "ana"}),
    ],
)
async def test_resume_and_decisions_bloqueados_devuelven_403_con_rule(
    mock_engine, method, path, body
):
    from astromesh.errors import ProviderBlockedError

    setattr(mock_engine, method, AsyncMock(side_effect=ProviderBlockedError("blocked", rule="r.x")))
    set_workflow_engine(mock_engine)
    async with AsyncClient(transport=ASGITransport(app=_make_app()), base_url="http://test") as ac:
        resp = await ac.post(path, json=body)
    assert resp.status_code == 403
    assert resp.json()["detail"]["rule"] == "r.x"
