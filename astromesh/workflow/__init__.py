# astromesh/workflow/__init__.py
from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from astromesh.errors import AgentRunTimeout, BudgetExceededError, ProviderBlockedError
from astromesh.observability.tracing import SpanStatus, TracingContext
from astromesh.workflow.executor import StepExecutor
from astromesh.workflow.loader import WorkflowLoader
from astromesh.workflow.models import (
    StepStatus as WfStepStatus,
)
from astromesh.workflow.models import (
    StepType,
    WorkflowRun,
    WorkflowRunResult,
    WorkflowSpec,
)
from astromesh.workflow.store import InMemoryRunStore, WorkflowRunStore

# Runtime-reserved context keys that carry credentials. The trigger is persisted with the run (and
# returned by `GET /v1/workflows/runs/{id}`), so these never go into it, whoever the caller is.
_CLAVES_SECRETAS = frozenset({"_provider_override"})


def _sin_claves_secretas(trigger: dict[str, Any]) -> dict[str, Any]:
    contexto = trigger.get("context") if isinstance(trigger, dict) else None
    if not isinstance(contexto, dict) or not _CLAVES_SECRETAS & contexto.keys():
        return trigger
    limpio = {k: v for k, v in contexto.items() if k not in _CLAVES_SECRETAS}
    return {**trigger, "context": limpio}


class WorkflowEngine:
    """Loads workflow YAML specs and orchestrates multi-step execution."""

    def __init__(
        self,
        workflows_dir: str,
        runtime,
        tool_registry,
        store: WorkflowRunStore | None = None,
    ):
        self._workflows_dir = workflows_dir
        self._runtime = runtime
        self._tool_registry = tool_registry
        self._workflows: dict[str, WorkflowSpec] = {}
        self._executor: StepExecutor | None = None
        self._store: WorkflowRunStore = store if store is not None else InMemoryRunStore()
        # Credenciales de la corrida, solo en memoria. El store persiste el
        # trigger y `GET /v1/workflows/runs/{id}` lo devuelve.
        self._run_connections: dict[str, dict] = {}

    async def bootstrap(self):
        loader = WorkflowLoader(self._workflows_dir)
        self._workflows = loader.load_all()
        self._executor = StepExecutor(runtime=self._runtime, tool_registry=self._tool_registry)

        if hasattr(self._store, "initialize"):
            await self._store.initialize()
        await self.mark_orphaned_failed()
        await self.sweep_expired(now=datetime.now(UTC).isoformat())

    def list_workflows(self) -> list[str]:
        return list(self._workflows.keys())

    def get_workflow(self, name: str) -> WorkflowSpec | None:
        return self._workflows.get(name)

    def register_workflow(self, spec: WorkflowSpec) -> None:
        """Registra (o reemplaza) un workflow en runtime, además de los cargados
        del dir en bootstrap. Habilita correr blueprints generados dinámicamente."""
        self._workflows[spec.name] = spec

    async def run(
        self,
        workflow_name: str,
        trigger: dict[str, Any],
        connections: dict | None = None,
    ) -> WorkflowRunResult:
        """Starts a new durable run: creates a WorkflowRun in the store, then drives it.

        Synchronous façade: a workflow with no WAIT step returns the full
        WorkflowRunResult (status "completed"/"failed") as before. A workflow that
        hits a WAIT step returns early with status "suspended" and a run_id that
        can be used to resume later.
        """
        wf = self._workflows.get(workflow_name)
        if not wf:
            raise ValueError(f"Workflow '{workflow_name}' not found")

        run = WorkflowRun(
            run_id=str(uuid.uuid4()),
            workflow_name=workflow_name,
            status="running",
            current_index=0,
            context={"trigger": _sin_claves_secretas(trigger), "steps": {}},
            created_at=datetime.now(UTC).isoformat(),
        )
        await self._store.create(run)
        if connections:
            self._run_connections[run.run_id] = dict(connections)
        try:
            result = await self._drive(wf, run)
        except Exception:
            self._run_connections.pop(run.run_id, None)
            raise
        if result.status != "suspended":
            self._run_connections.pop(run.run_id, None)
        return result

    async def resume(self, run_id: str, payload: dict[str, Any]) -> WorkflowRunResult:
        """Resumes a suspended run: injects `payload` as the wait step's output,
        marks the run "running" again, and drives it to completion (or the next
        suspend). Raises ValueError if the run doesn't exist or isn't suspended.
        """
        run = await self._store.load(run_id)
        if run is None:
            raise ValueError(f"Run '{run_id}' not found")
        if run.status != "suspended":
            raise ValueError(f"Run '{run_id}' is not suspended (status={run.status})")

        wf = self._workflows.get(run.workflow_name)
        if not wf:
            raise ValueError(f"Workflow '{run.workflow_name}' not found")

        # el step wait está en current_index-1; inyectar el payload como su output
        wait_idx = run.current_index - 1
        if 0 <= wait_idx < len(wf.steps):
            run.context["steps"][wf.steps[wait_idx].name] = {"output": payload}
        run.context["resume"] = payload
        run.status = "running"
        await self._store.save(run)
        return await self._drive(wf, run)

    async def list_pending_approvals(self, approver: str | None = None) -> list[WorkflowRun]:
        runs = [r for r in await self._store.list_by_status("suspended") if r.pending_approval]
        if approver is not None:
            runs = [r for r in runs if (r.pending_approval or {}).get("approver") == approver]
        return runs

    async def approve(
        self, run_id: str, approver: str, comment: str | None, decided_at: str
    ) -> WorkflowRunResult:
        return await self._decide(run_id, True, approver, comment, decided_at)

    async def reject(
        self, run_id: str, approver: str, comment: str | None, decided_at: str
    ) -> WorkflowRunResult:
        return await self._decide(run_id, False, approver, comment, decided_at)

    async def _decide(
        self,
        run_id: str,
        approved: bool,
        approver: str,
        comment: str | None,
        decided_at: str,
    ) -> WorkflowRunResult:
        run = await self._store.load(run_id)
        if run is None:
            raise ValueError(f"Run '{run_id}' not found")
        if run.status != "suspended" or not run.pending_approval:
            raise ValueError(f"Run '{run_id}' is not awaiting approval (status={run.status})")

        wf = self._workflows.get(run.workflow_name)
        if not wf:
            raise ValueError(f"Workflow '{run.workflow_name}' not found")

        approval_idx = run.current_index - 1  # the APPROVAL step sits just before current_index
        step = wf.steps[approval_idx] if 0 <= approval_idx < len(wf.steps) else None
        decision = {
            "approved": approved,
            "approver": approver,
            "comment": comment,
            "decided_at": decided_at,
        }
        if step is not None:
            run.context["steps"][step.name] = {"output": decision}
        run.pending_approval = None

        if approved:
            run.status = "running"
            await self._store.save(run)
            return await self._drive(wf, run)

        # rejected
        on_reject = (step.approval or {}).get("on_reject") if step is not None else None
        step_index = {s.name: i for i, s in enumerate(wf.steps)}
        if on_reject and on_reject in step_index:
            run.status = "running"
            run.current_index = step_index[on_reject]
            await self._store.save(run)
            return await self._drive(wf, run)

        run.status = "rejected"
        run.updated_at = decided_at
        await self._store.save(run)
        self._run_connections.pop(run.run_id, None)
        return WorkflowRunResult(
            workflow_name=run.workflow_name, status="rejected", run_id=run.run_id
        )

    async def _drive(self, wf: WorkflowSpec, run: WorkflowRun) -> WorkflowRunResult:
        """Drive the run and drop in-memory connections once it is no longer suspended."""
        try:
            result = await self._drive_steps(wf, run)
        except Exception:
            self._run_connections.pop(run.run_id, None)
            raise
        if result.status != "suspended":
            self._run_connections.pop(run.run_id, None)
        return result

    async def _drive_steps(self, wf: WorkflowSpec, run: WorkflowRun) -> WorkflowRunResult:
        """Executes wf from run.current_index; checkpoints the run after each step;
        stops and persists as "suspended" if a step returns SUSPENDED (a WAIT step).
        """
        tracing = TracingContext(agent_name=f"workflow:{run.workflow_name}", session_id="")
        root_span = tracing.start_span(
            "workflow.run", {"workflow": run.workflow_name, "trigger_type": wf.trigger}
        )

        # Un executor por corrida: lleva el trace_id y la sesión del run, para que
        # todos los pasos cuelguen del mismo árbol en vez de abrir uno cada uno.
        # Un executor inyectado que no sepa atarse (los stubs de test) se usa tal cual.
        executor = self._executor
        if hasattr(executor, "bind"):
            executor = executor.bind(
                parent_trace_id=tracing.trace_id,
                session_id=run.run_id,
                connections=self._run_connections.get(run.run_id),
            )

        start = time.time()
        step_results: dict[str, Any] = {}
        context = run.context
        status = "completed"

        try:
            # Build step index for goto lookups
            step_index = {s.name: i for i, s in enumerate(wf.steps)}
            i = run.current_index

            while i < len(wf.steps):
                step = wf.steps[i]
                step_span = tracing.start_span(
                    f"step.{step.name}",
                    {"step_type": step.step_type.value},
                    parent_span_id=root_span.span_id,
                )

                result = await executor.execute_step(step, context)
                step_results[step.name] = result

                if step.step_type == StepType.PARALLEL and isinstance(result.output, dict):
                    # Cada rama queda direccionable por su propio nombre, igual que
                    # si hubiera sido un paso suelto: `steps.<rama>` y el resultado
                    # de la corrida las listan una por una.
                    for sub_name, sub_result in (result.output.get("_sub_results") or {}).items():
                        step_results[sub_name] = sub_result
                        context["steps"][sub_name] = {"output": sub_result.output}
                    context.setdefault("when", {}).update(result.output.get("_when") or {})

                if result.condition_matched is not None:
                    # Slot dedicado: el compilador de cadenas lo lee para armar la
                    # regla `default` (dispara sólo si ningún `when` matcheó).
                    context.setdefault("when", {})[step.name] = result.condition_matched

                if result.status == WfStepStatus.SKIPPED:
                    tracing.finish_span(step_span)
                    context["steps"][step.name] = {"output": None, "skipped": True}
                    run.current_index = i + 1
                    run.updated_at = datetime.now(UTC).isoformat()
                    await self._store.save(run)
                    i += 1
                    continue

                if result.status == WfStepStatus.SUSPENDED:
                    tracing.finish_span(step_span)
                    run.status = "suspended"
                    run.current_index = i + 1  # resume after the wait
                    run.resume_key = (result.output or {}).get("resume_key")
                    run.pending_approval = (result.output or {}).get("pending_approval")
                    timeout = (result.output or {}).get("timeout_seconds")
                    run.expires_at = (
                        (datetime.now(UTC) + timedelta(seconds=timeout)).isoformat()
                        if timeout
                        else None
                    )
                    run.updated_at = datetime.now(UTC).isoformat()
                    await self._store.save(run)
                    tracing.finish_span(root_span)
                    elapsed = (time.time() - start) * 1000
                    return WorkflowRunResult(
                        workflow_name=run.workflow_name,
                        status="suspended",
                        steps=step_results,
                        trace=tracing.to_dict(),
                        duration_ms=elapsed,
                        run_id=run.run_id,
                    )

                if result.status == WfStepStatus.ERROR:
                    tracing.finish_span(step_span, status=SpanStatus.ERROR)
                    if step.on_error == "continue":
                        # Efecto secundario opcional: se registra el fallo y la
                        # corrida sigue. Sin esto, "continue" caía al goto, no
                        # existía como paso, y tumbaba el workflow entero.
                        context["steps"][step.name] = {"output": None, "error": result.error}
                        run.current_index = i + 1
                        run.updated_at = datetime.now(UTC).isoformat()
                        await self._store.save(run)
                        i += 1
                        continue
                    if step.on_error and step.on_error != "fail":
                        # Jump to error handler step
                        context["steps"][step.name] = {
                            "output": result.output,
                            "error": result.error,
                        }
                        if step.on_error in step_index:
                            i = step_index[step.on_error]
                            run.current_index = i
                            run.updated_at = datetime.now(UTC).isoformat()
                            await self._store.save(run)
                            continue
                    status = "failed"
                    run.error = result.error
                    break
                tracing.finish_span(step_span)

                # Store result in context for subsequent steps
                context["steps"][step.name] = {"output": result.output}

                # Handle switch goto — jump to target step, execute it, then stop
                if step.step_type == StepType.SWITCH and result.output:
                    goto = result.output.get("goto")
                    if goto and goto in step_index:
                        goto_step = wf.steps[step_index[goto]]
                        goto_span = tracing.start_span(
                            f"step.{goto_step.name}",
                            {"step_type": goto_step.step_type.value},
                            parent_span_id=root_span.span_id,
                        )
                        goto_result = await executor.execute_step(goto_step, context)
                        step_results[goto_step.name] = goto_result
                        if goto_result.status == WfStepStatus.SUSPENDED:
                            tracing.finish_span(goto_span)
                            run.status = "suspended"
                            run.current_index = (
                                step_index[goto_step.name] + 1
                            )  # resume after the wait
                            run.resume_key = (goto_result.output or {}).get("resume_key")
                            run.pending_approval = (goto_result.output or {}).get(
                                "pending_approval"
                            )
                            timeout = (goto_result.output or {}).get("timeout_seconds")
                            run.expires_at = (
                                (datetime.now(UTC) + timedelta(seconds=timeout)).isoformat()
                                if timeout
                                else None
                            )
                            run.updated_at = datetime.now(UTC).isoformat()
                            await self._store.save(run)
                            tracing.finish_span(root_span)
                            elapsed = (time.time() - start) * 1000
                            return WorkflowRunResult(
                                workflow_name=run.workflow_name,
                                status="suspended",
                                steps=step_results,
                                trace=tracing.to_dict(),
                                duration_ms=elapsed,
                                run_id=run.run_id,
                            )
                        if goto_result.status == WfStepStatus.ERROR:
                            tracing.finish_span(goto_span, status=SpanStatus.ERROR)
                            status = "failed"
                            run.error = goto_result.error
                        else:
                            tracing.finish_span(goto_span)
                            context["steps"][goto_step.name] = {"output": goto_result.output}
                        run.current_index = step_index[goto_step.name] + 1
                        break

                run.current_index = i + 1
                run.updated_at = datetime.now(UTC).isoformat()
                await self._store.save(run)
                i += 1

        except (AgentRunTimeout, BudgetExceededError, ProviderBlockedError):
            # El plazo de la corrida de un agente sube tal cual (la ruta responde 504), y un
            # bloqueo de política también (la ruta responde 403 con la regla).
            run.status = "failed"
            run.updated_at = datetime.now(UTC).isoformat()
            await self._store.save(run)
            tracing.finish_span(root_span, status=SpanStatus.ERROR)
            raise
        except Exception:  # noqa: BLE001  (el fallo del paso se reporta como estado, no se propaga)
            status = "failed"
            run.status = status
            run.updated_at = datetime.now(UTC).isoformat()
            await self._store.save(run)
            tracing.finish_span(root_span, status=SpanStatus.ERROR)
            elapsed = (time.time() - start) * 1000
            return WorkflowRunResult(
                workflow_name=run.workflow_name,
                status=status,
                steps=step_results,
                trace=tracing.to_dict(),
                duration_ms=elapsed,
                run_id=run.run_id,
            )

        run.status = status
        run.updated_at = datetime.now(UTC).isoformat()
        await self._store.save(run)

        tracing.finish_span(root_span)
        elapsed = (time.time() - start) * 1000

        # Output is the last executed step's output
        last_step_name = list(step_results.keys())[-1] if step_results else None
        output = step_results[last_step_name].output if last_step_name else None

        return WorkflowRunResult(
            workflow_name=run.workflow_name,
            status=status,
            steps=step_results,
            output=output,
            trace=tracing.to_dict(),
            duration_ms=elapsed,
            run_id=run.run_id,
        )

    async def sweep_expired(self, now: str) -> int:
        n = 0
        for run in await self._store.list_by_status("suspended"):
            if not (run.expires_at and run.expires_at < now):
                continue
            if run.pending_approval:
                await self.reject(
                    run.run_id, approver="system:timeout", comment=None, decided_at=now
                )
            else:
                run.status = "expired"
                run.error = "wait timed out"
                await self._store.save(run)
            n += 1
        return n

    async def mark_orphaned_failed(
        self, now: str | None = None, orphan_after_seconds: int = 0
    ) -> int:
        """Marca runs 'running' como 'failed' (huérfanos de un proceso muerto).

        Con ``orphan_after_seconds<=0`` (default) marca TODOS los runs 'running' —
        correcto SOLO en bootstrap, donde ningún proceso está driveando runs. Para
        uso periódico pasá ``orphan_after_seconds>0``: solo marca runs sin progreso
        reciente (``updated_at`` más viejo que ``now - orphan_after_seconds``, o sin
        ``updated_at``), para no matar por error un run activo que checkpointea
        ``updated_at`` por-step.
        """
        threshold: datetime | None = None
        if orphan_after_seconds > 0:
            ref = datetime.fromisoformat(now) if now else datetime.now(UTC)
            threshold = ref - timedelta(seconds=orphan_after_seconds)

        n = 0
        for run in await self._store.list_by_status("running"):
            if threshold is not None and run.updated_at:
                try:
                    last = datetime.fromisoformat(run.updated_at)
                except ValueError:
                    last = None
                if last is not None and last >= threshold:
                    continue  # progreso reciente → vivo, no tocar
            run.status = "failed"
            run.error = "orphaned: process died mid-run"
            await self._store.save(run)
            n += 1
        return n
