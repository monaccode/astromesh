# astromesh/api/routes/workflows.py
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from astromesh.api.usage import usage_from_trace
from astromesh.errors import (
    AgentRunTimeout,
    BudgetExceededError,
    ProviderBlockedError,
    model_provider_error_payload,
)
from astromesh.workflow.loader import WorkflowLoader

router = APIRouter(prefix="/workflows", tags=["workflows"])

_engine = None


def set_workflow_engine(engine) -> None:
    global _engine
    _engine = engine


class WorkflowRunRequest(BaseModel):
    query: str = ""
    trigger: dict[str, Any] | None = None


class ResumeRequest(BaseModel):
    payload: dict[str, Any] = {}


class DecisionRequest(BaseModel):
    approver: str
    comment: str | None = None


class RegisterBlueprintRequest(BaseModel):
    workflow: dict[str, Any]
    agents: list[dict[str, Any]] = []
    rag_pipelines: list[dict[str, Any]] = []


@router.get("/")
async def list_workflows():
    if not _engine:
        return {"workflows": []}
    return {"workflows": _engine.list_workflows()}


@router.get("/runs/{run_id}")
async def get_run(run_id: str):
    if not _engine:
        raise HTTPException(status_code=503, detail="Workflow engine not initialized")
    run = await _engine._store.load(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return {
        "run_id": run.run_id,
        "workflow_name": run.workflow_name,
        "status": run.status,
        "current_index": run.current_index,
        "context": run.context,
        "error": run.error,
    }


@router.post("/runs/{run_id}/resume")
async def resume_run(run_id: str, request: ResumeRequest):
    if not _engine:
        raise HTTPException(status_code=503, detail="Workflow engine not initialized")
    try:
        result = await _engine.resume(run_id, request.payload)
    except ProviderBlockedError as e:
        raise HTTPException(status_code=403, detail=model_provider_error_payload(e)) from e
    except ValueError as e:
        msg = str(e)
        if "not found" in msg:
            raise HTTPException(status_code=404, detail=msg) from e
        raise HTTPException(status_code=409, detail=msg) from e
    if result.status == "suspended":
        return {"run_id": result.run_id, "status": result.status}
    return {
        "run_id": result.run_id,
        "status": result.status,
        "steps": {
            k: {"status": v.status.value, "output": v.output, "error": v.error}
            for k, v in result.steps.items()
        },
    }


@router.get("/approvals")
async def list_approvals(approver: str | None = None):
    if not _engine:
        raise HTTPException(status_code=503, detail="Workflow engine not initialized")
    runs = await _engine.list_pending_approvals(approver)
    return {
        "approvals": [
            {
                "run_id": r.run_id,
                "workflow_name": r.workflow_name,
                "step_name": (r.pending_approval or {}).get("step_name"),
                "approver": (r.pending_approval or {}).get("approver"),
                "prompt": (r.pending_approval or {}).get("prompt"),
                "created_at": r.created_at,
                "expires_at": r.expires_at,
            }
            for r in runs
        ]
    }


async def _decide_endpoint(run_id: str, request: DecisionRequest, approved: bool):
    if not _engine:
        raise HTTPException(status_code=503, detail="Workflow engine not initialized")
    decided_at = datetime.now(UTC).isoformat()
    fn = _engine.approve if approved else _engine.reject
    try:
        result = await fn(run_id, request.approver, request.comment, decided_at)
    except ProviderBlockedError as e:
        raise HTTPException(status_code=403, detail=model_provider_error_payload(e)) from e
    except ValueError as e:
        msg = str(e)
        if "not found" in msg:
            raise HTTPException(status_code=404, detail=msg) from e
        raise HTTPException(status_code=409, detail=msg) from e
    return {"run_id": result.run_id, "status": result.status}


@router.post("/runs/{run_id}/approve")
async def approve_run(run_id: str, request: DecisionRequest):
    return await _decide_endpoint(run_id, request, approved=True)


@router.post("/runs/{run_id}/reject")
async def reject_run(run_id: str, request: DecisionRequest):
    return await _decide_endpoint(run_id, request, approved=False)


@router.post("/register")
async def register_blueprint(request: RegisterBlueprintRequest):
    if not _engine or getattr(_engine, "_runtime", None) is None:
        raise HTTPException(status_code=503, detail="Workflow engine/runtime not initialized")
    runtime = _engine._runtime
    try:
        # 1) RAG primero (para que el KB resuelva al deployar agentes)
        rag_names = [runtime.register_rag_pipeline(r) for r in request.rag_pipelines]
        # 2) agentes: register (draft) + deploy (build → ejecutable)
        agent_names = []
        for a in request.agents:
            await runtime.register_agent(a)
            name = a.get("metadata", {}).get("name")
            await runtime.deploy_agent(name)
            agent_names.append(name)
        # 3) workflow
        if request.workflow.get("kind") != "Workflow":
            raise ValueError(f"Expected kind: Workflow, got: {request.workflow.get('kind')}")
        spec = WorkflowLoader("")._parse(request.workflow)
        _engine.register_workflow(spec)
    except (ValueError, KeyError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"workflow_name": spec.name, "agents": agent_names, "rag_pipelines": rag_names}


@router.get("/{name}")
async def get_workflow(name: str):
    if not _engine:
        raise HTTPException(status_code=503, detail="Workflow engine not initialized")
    wf = _engine.get_workflow(name)
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow '{name}' not found")
    return {
        "name": wf.name,
        "version": wf.version,
        "namespace": wf.namespace,
        "description": wf.description,
        "trigger": wf.trigger,
        "timeout_seconds": wf.timeout_seconds,
        "steps": [{"name": s.name, "type": s.step_type.value} for s in wf.steps],
    }


@router.post("/{name}/run")
async def run_workflow(name: str, request: WorkflowRunRequest):
    if not _engine:
        raise HTTPException(status_code=503, detail="Workflow engine not initialized")
    trigger = request.trigger or {"query": request.query}
    try:
        result = await _engine.run(name, trigger=trigger)
    except BudgetExceededError as e:
        raise HTTPException(
            status_code=422, detail={**e.payload(), "usage": usage_from_trace(e.trace)}
        ) from e
    except AgentRunTimeout as e:
        raise HTTPException(
            status_code=504,
            detail={"error": "timeout", "agent": e.agent, "timeout_seconds": e.timeout_seconds},
        ) from e
    except ProviderBlockedError as e:
        raise HTTPException(status_code=403, detail=model_provider_error_payload(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
    if result.status == "suspended":
        return {"run_id": result.run_id, "status": result.status}
    return {
        "run_id": result.run_id,
        "workflow_name": result.workflow_name,
        "status": result.status,
        "output": result.output,
        "steps": {
            k: {"status": v.status.value, "output": v.output, "error": v.error}
            for k, v in result.steps.items()
        },
        "trace": result.trace,
        "duration_ms": result.duration_ms,
    }
