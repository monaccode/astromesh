import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from astromesh.api.usage import usage_from_trace
from astromesh.errors import (
    AgentRunTimeout,
    BudgetExceededError,
    ProviderBlockedError,
    SharedMemoryUnavailableError,
)
from astromesh.runtime.engine import _PENDIENTES

router = APIRouter()
logger = logging.getLogger(__name__)

# Generous: one run emits a handful of events. A full queue means something is
# very wrong (a runaway loop), which is why it's logged rather than ignored.
_EVENT_QUEUE_MAX = 1000

# How long to wait on the queue before re-checking whether the run has finished.
# Same shape as ASTROMESH_SSE_POLL_INTERVAL in api/routes/agent_channels.py.
_POLL_INTERVAL = 0.05

# Dominio de `origen` (igual que `AgentRunRequest.origen` en api/routes/agents.py).
_ORIGENES = frozenset({"humano", "agente"})

_runtime = None


def set_runtime(runtime):
    global _runtime
    _runtime = runtime


class ConnectionManager:
    def __init__(self):
        self.active_connections: dict[str, list[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, session_id: str):
        await websocket.accept()
        if session_id not in self.active_connections:
            self.active_connections[session_id] = []
        self.active_connections[session_id].append(websocket)

    def disconnect(self, websocket: WebSocket, session_id: str):
        if session_id in self.active_connections:
            self.active_connections[session_id].remove(websocket)
            if not self.active_connections[session_id]:
                del self.active_connections[session_id]

    async def send_message(self, message: dict, websocket: WebSocket):
        await websocket.send_json(message)


manager = ConnectionManager()


async def _run_and_stream(
    websocket: WebSocket,
    agent_name: str,
    session_id: str,
    query: str,
    desde_humano: bool = True,
    connections: dict | None = None,
):
    """Run the agent, streaming its events to the socket as they happen.

    The callback only enqueues, so a slow socket can never stall the agent. The
    run itself is a task, so this coroutine can forward events *while* it is in
    flight rather than all at once at the end.
    """
    queue: asyncio.Queue = asyncio.Queue(maxsize=_EVENT_QUEUE_MAX)

    def on_event(event: dict) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            # Dropping a tool_call means a consumer's UI never mounts that
            # component — worth a loud line rather than silent truncation.
            logger.warning(
                "run event queue full for agent=%s session=%s; dropping %s",
                agent_name,
                session_id,
                event.get("type"),
            )

    await manager.send_message(
        {"type": "status", "status": "processing", "agent": agent_name}, websocket
    )

    run_task = asyncio.create_task(
        _runtime.run(
            agent_name,
            query,
            session_id,
            on_event=on_event,
            connections=connections,
            desde_humano=desde_humano,
        )
    )

    try:
        # The exit condition is the whole trick: the run must be finished AND the
        # queue drained. That makes "flush before done" structural rather than a
        # race someone has to remember to win — sending done with events still
        # queued would render a run that never finished.
        # The short poll mirrors the SSE route in api/routes/agent_channels.py,
        # which documents the same approach.
        while not run_task.done() or not queue.empty():
            try:
                event = await asyncio.wait_for(queue.get(), timeout=_POLL_INTERVAL)
            except TimeoutError:
                continue
            await websocket.send_json(event)
    finally:
        # If we leave this loop by exception — the client vanished mid-run — do not
        # leave an agent burning model calls for a socket nobody is reading.
        if not run_task.done():
            run_task.cancel()
        # Retrieve the task's outcome so asyncio never logs "Task exception was
        # never retrieved" for it. A clean cancellation is expected and swallowed;
        # anything else is logged, not re-raised — the exception that got us into
        # this finally (if any) is what must keep propagating, not a teardown
        # failure in the task we're cleaning up after.
        try:
            await run_task
        except asyncio.CancelledError:
            pass
        except (BudgetExceededError, ProviderBlockedError, SharedMemoryUnavailableError):
            # Not a crash: the same exception is handled right below.
            pass
        except Exception:
            logger.exception(
                "run task raised during teardown agent=%s session=%s", agent_name, session_id
            )

    try:
        result = await run_task
    except BudgetExceededError as e:
        await manager.send_message(
            {
                "type": "error",
                **e.payload(),
                "message": str(e),
                "usage": usage_from_trace(e.trace),
            },
            websocket,
        )
        return
    except AgentRunTimeout as e:
        await manager.send_message(
            {
                "type": "error",
                "error": "timeout",
                "message": str(e),
                "agent": e.agent,
                "timeout_seconds": e.timeout_seconds,
            },
            websocket,
        )
        return
    except ProviderBlockedError as e:
        # A policy block is not a crash: one info line, never the prompt.
        logger.info("agent run blocked agent=%s session=%s rule=%s", agent_name, session_id, e.rule)
        await manager.send_message(
            {
                "type": "error",
                "error": "model_provider_blocked",
                "message": str(e),
                "hint": e.hint,
                "rule": e.rule,
            },
            websocket,
        )
        return
    except SharedMemoryUnavailableError as e:
        # A required shared memory that is down: one warning line, no traceback.
        logger.warning(
            "agent run: shared memory unavailable agent=%s session=%s reason=%s",
            agent_name,
            session_id,
            e.reason,
        )
        await manager.send_message({"type": "error", **e.payload()}, websocket)
        return
    except Exception as e:
        logger.exception("agent run failed agent=%s session=%s", agent_name, session_id)
        await manager.send_message({"type": "error", "message": str(e)}, websocket)
        return

    # Lectura sin consumir: el cliente (Orrery) necesita saber qué espera un "si".
    pendiente = _PENDIENTES.pendiente(session_id)
    await manager.send_message(
        {
            "type": "done",
            "answer": result.get("answer", ""),
            "session_id": session_id,
            "usage": usage_from_trace(result.get("trace")),
            "propuestas": result.get("propuestas") or [],
            "blocked": bool(result.get("blocked")),
            "guardrail": result.get("guardrail"),
            "budget": result.get("budget"),
            "loop_signals": result.get("loop_signals") or [],
            "pendiente": (
                {"tool": pendiente["tool"], "argumentos": pendiente["argumentos"]}
                if pendiente is not None and not pendiente["ok"]
                else None
            ),
        },
        websocket,
    )


@router.websocket("/ws/agent/{agent_name}")
async def agent_websocket(websocket: WebSocket, agent_name: str):
    session_id = websocket.query_params.get("session_id", "default")
    await manager.connect(websocket, session_id)
    try:
        while True:
            data = await websocket.receive_text()

            try:
                message = json.loads(data)
                query = message.get("query", "")
            except (ValueError, AttributeError) as e:
                # Previously an unparseable payload killed the connection.
                await manager.send_message(
                    {"type": "error", "message": f"invalid JSON: {e}"}, websocket
                )
                continue

            origen = message.get("origen", "humano")
            if not isinstance(origen, str) or origen not in _ORIGENES:
                # Un valor desconocido NO cae en humano: eso le regalaría a un
                # agente remoto el poder de confirmar. Error y no corre.
                await manager.send_message(
                    {
                        "type": "error",
                        "message": f"invalid origen {origen!r}: expected 'humano' or 'agente'",
                    },
                    websocket,
                )
                continue

            connections = message.get("connections")
            if connections is not None and not isinstance(connections, dict):
                # Mismo dominio que `AgentRunRequest.connections` (dict | None).
                # El mensaje no incluye el valor: son credenciales.
                await manager.send_message(
                    {"type": "error", "message": "invalid connections: expected an object"},
                    websocket,
                )
                continue

            if not _runtime:
                await manager.send_message(
                    {"type": "error", "message": "Runtime not initialized"}, websocket
                )
                continue

            await _run_and_stream(
                websocket,
                agent_name,
                session_id,
                query,
                desde_humano=(origen == "humano"),
                connections=connections,
            )
    except WebSocketDisconnect:
        pass
    finally:
        # Unconditional: any exit path — a clean disconnect, a RuntimeError, a
        # cancellation, an unexpected Starlette error — must deregister the
        # socket. session_id defaults to "default", so a leak here means
        # anonymous connections pile into one list that never shrinks.
        manager.disconnect(websocket, session_id)
