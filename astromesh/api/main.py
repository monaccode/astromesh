import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from astromesh import __version__
from astromesh.api import ws
from astromesh.api.routes import (
    agent_channels,
    agents,
    dashboard,
    integrations,
    memory,
    mesh,
    metrics,
    rag,
    rag_resources,
    system,
    templates,
    tools,
    traces,
    whatsapp,
    workflows,
)
from astromesh.logging_config import setup_logging

setup_logging()

logger = logging.getLogger(__name__)


def _resolve_config_dir() -> str:
    """Pick the config dir: explicit env > cwd/config > bundled defaults > repo source > 'config'."""
    env_val = os.environ.get("ASTROMESH_CONFIG_DIR", "").strip()
    if env_val:
        return env_val
    cwd_config = Path("config")
    if cwd_config.is_dir():
        return str(cwd_config.resolve())
    try:
        import astromesh as _astromesh

        pkg_dir = Path(_astromesh.__file__).resolve().parent
        # Wheel install: config force-included under the package
        bundled = pkg_dir / "_bundled" / "config"
        if bundled.is_dir():
            return str(bundled)
        # Editable/source install: <repo>/config next to the package dir
        repo_config = pkg_dir.parent / "config"
        if repo_config.is_dir():
            return str(repo_config)
    except Exception:  # noqa: BLE001, S110  (sondeo del layout de instalación: si no se puede inspeccionar, se cae al default)
        pass
    return "config"


async def _bootstrap_workflow_engine(app: FastAPI, runtime, config_dir: str) -> None:
    """Instancia el WorkflowEngine y lo deja disponible para las rutas.

    El motor existía desde hacía varias versiones pero nunca se instanciaba fuera
    de los tests: `set_workflow_engine` no se llamaba desde acá, así que
    /v1/workflows/ devolvía [] siempre y ningún workflow corría en producción.
    """
    app.state.workflow_engine = None
    try:
        from astromesh.core.tools import ToolRegistry
        from astromesh.workflow import WorkflowEngine

        tool_registry = ToolRegistry()
        if runtime is not None:
            runtime.attach_tool_registry(tool_registry)
        engine = WorkflowEngine(
            workflows_dir=str(Path(config_dir) / "workflows"),
            runtime=runtime,
            tool_registry=tool_registry,
        )
        await engine.bootstrap()
        for wf_spec in runtime.compiled_chains().values():
            engine.register_workflow(wf_spec)
        workflows.set_workflow_engine(engine)
        app.state.workflow_engine = engine
        logger.info(
            "WorkflowEngine listo: workflows_cargados=%d",
            len(engine.list_workflows()),
        )
    except Exception:
        # Un workflow mal escrito no puede impedir que arranque la API: los agentes
        # siguen sirviendo aunque el motor de workflows quede fuera.
        logger.exception("WorkflowEngine bootstrap falló (config_dir=%s)", config_dir)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Bootstrap AgentRuntime for `uvicorn astromesh.api.main:app` (astromeshd sets runtime before serve)."""
    skip = os.environ.get("ASTROMESH_SKIP_RUNTIME", "").lower() in ("1", "true", "yes")
    if skip:
        yield
        return

    from astromesh.api.routes import agent_channels as agent_channels_route
    from astromesh.api.routes import agents as agents_route
    from astromesh.api.routes import memory as memory_route
    from astromesh.api.routes import system as system_route
    from astromesh.api.routes import whatsapp as whatsapp_route
    from astromesh.runtime.engine import AgentRuntime

    if agents_route._runtime is not None:
        # Runtime was injected before serve (e.g. astromeshd). Keep other route modules
        # in sync — tests that temporarily replace agents._runtime can otherwise leave
        # memory/system/whatsapp unwired on the next lifespan if teardown order restores
        # agents._runtime after the prior finally cleared the other routes.
        r = agents_route._runtime
        system_route.set_runtime(r)
        memory_route.set_runtime(r)
        whatsapp_route.set_runtime(r)
        agent_channels_route.set_runtime(r)
        ws.set_runtime(r)
        yield
        return

    config_dir = _resolve_config_dir()
    runtime = AgentRuntime(config_dir=config_dir)
    try:
        await runtime.bootstrap()
    except Exception:
        logger.exception("AgentRuntime bootstrap failed (config_dir=%s)", config_dir)
        raise

    n_agents = len(runtime.list_agents())
    logger.info(
        "AgentRuntime ready: config_dir=%s agents_loaded=%d",
        config_dir,
        n_agents,
    )

    agents_route.set_runtime(runtime)
    system_route.set_runtime(runtime)
    memory_route.set_runtime(runtime)
    whatsapp_route.set_runtime(runtime)
    agent_channels_route.set_runtime(runtime)
    ws.set_runtime(runtime)

    await _bootstrap_workflow_engine(app, runtime, config_dir)

    try:
        yield
    finally:
        agents_route.set_runtime(None)
        system_route.set_runtime(None)
        memory_route.set_runtime(None)
        whatsapp_route.set_runtime(None)
        agent_channels_route.set_runtime(None)
        ws.set_runtime(None)
        workflows.set_workflow_engine(None)
        app.state.workflow_engine = None
        # Los clientes HTTP de las tools a2a (RemoteAgent) se cierran en su loop.
        await runtime.aclose()


app = FastAPI(
    title="Astromesh Agent Runtime API",
    version=__version__,
    lifespan=lifespan,
)

# CORS — allow Cortex (Electron), Forge, and any origin for Cloud Run deployments
cors_origins = os.getenv("ASTROMESH_CORS_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(agents.router, prefix="/v1")
app.include_router(memory.router, prefix="/v1")
app.include_router(tools.router, prefix="/v1")
# El catálogo de integraciones es estático: no necesita set_runtime.
app.include_router(integrations.router, prefix="/v1")
app.include_router(rag.router, prefix="/v1")
app.include_router(rag_resources.router, prefix="/v1")
app.include_router(ws.router, prefix="/v1")
app.include_router(whatsapp.router, prefix="/v1")
app.include_router(agent_channels.router, prefix="/v1")
app.include_router(system.router, prefix="/v1")
app.include_router(mesh.router, prefix="/v1")
app.include_router(traces.router, prefix="/v1")
app.include_router(metrics.router, prefix="/v1")
app.include_router(workflows.router, prefix="/v1")
app.include_router(dashboard.router, prefix="/v1")
app.include_router(templates.router, prefix="/v1")

# Optional Forge static files (embedded mode)
forge_static = Path(__file__).parent.parent / "static" / "forge"
if forge_static.exists():
    app.mount("/forge", StaticFiles(directory=str(forge_static), html=True), name="forge")


@app.get("/v1/health")
async def health():
    return {"status": "ok", "version": __version__}
