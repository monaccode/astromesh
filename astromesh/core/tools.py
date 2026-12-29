import os
import re
import time
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

try:
    from astromesh._native import RustRateLimiter

    _NATIVE_RATE_LIMITER = RustRateLimiter()
    _HAS_NATIVE_RL = True
except ImportError:
    _NATIVE_RATE_LIMITER = None
    _HAS_NATIVE_RL = False

# La clave del `context` de `ToolRegistry.execute` donde una tool deja atributos
# para SU span `tool.call` (runtime/engine.py, `tool_fn`). Un dict por llamada.
CLAVE_META_TOOL = "_tool_meta"

# Guard externo: recibe la ejecución siguiente y devuelve el resultado que ve el llamador.
# `(execute, tool_name, arguments, context) -> dict`. El runtime lo reinstala en cada
# registry nuevo (reload, deploy) y en el registry de los pasos `tool` de workflows.
ToolGuard = Callable[
    [Callable[..., Awaitable[dict]], str, dict, dict | None],
    Awaitable[dict],
]


class ToolType(StrEnum):
    INTERNAL = "internal"
    CLIENT = "client"
    MCP_STDIO = "mcp_stdio"
    MCP_SSE = "mcp_sse"
    MCP_HTTP = "mcp_http"
    WEBHOOK = "webhook"
    RAG = "rag"
    AGENT = "agent"
    INTEGRATION = "integration"
    A2A = "a2a"


@dataclass
class ToolDefinition:
    name: str
    description: str
    tool_type: ToolType
    parameters: dict
    handler: Callable | None = None
    mcp_config: dict = field(default_factory=dict)
    requires_approval: bool = False
    """Si la acción muta del lado del proveedor. Metadato: NO gatea nada.

    Sale de `action.mutates`, así que es True para las 15 acciones mutantes del
    catálogo — `whatsapp_send_text` incluida. Leerlo como si fuera un permiso
    obligaría a un agente a pedir confirmación antes de contestar un WhatsApp.
    """
    needs_confirmation: bool = False
    """Si una persona tiene que decir que sí antes de cada llamada.

    Lo declara el YAML del agente (`confirm: [...]`), no el catálogo: que un
    cliente deba confirmar es una decisión de producto del agente, no una
    propiedad de la API del proveedor.
    """
    timeout_seconds: int = 30
    rate_limit: dict | None = None
    agent_config: dict | None = None
    context_transform: str | None = None
    integration_config: dict | None = None
    hidden: bool = False
    """Registrada pero fuera de los schemas y de `execute`: ni el modelo la ve ni la puede
    llamar. La destapa quien la prepara (`preparar_tool`): hoy, `remember`, cuando sabe que
    hay un tipo escribible."""


class _DotDict(dict):
    """Dict subclass enabling dot-notation access for Jinja2 templates."""

    def __init__(self, data):
        super().__init__(data)
        for key, value in data.items():
            if isinstance(value, dict):
                self[key] = _DotDict(value)

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(f"No attribute '{key}'") from exc


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}
        self._mcp_clients: dict[str, Any] = {}
        self._call_counts: dict[str, list[float]] = {}
        self._runtime: Any | None = None
        self._guards: list[ToolGuard] = []

    def set_runtime(self, runtime):
        """Set the AgentRuntime reference for agent-as-tool execution."""
        self._runtime = runtime

    def set_guards(self, guards: list[ToolGuard]) -> None:
        """Replace the external guards. The first guard is the outermost."""
        self._guards = list(guards)

    def register(self, tool: ToolDefinition):
        self._tools[tool.name] = tool

    def register_internal(self, name, handler, description, parameters, **kwargs):
        self._tools[name] = ToolDefinition(
            name=name,
            description=description,
            tool_type=ToolType.INTERNAL,
            parameters=parameters,
            handler=handler,
            **kwargs,
        )

    def register_agent_tool(
        self,
        name: str,
        agent_name: str,
        description: str,
        parameters: dict | None = None,
        context_transform: str | None = None,
        **kwargs,
    ):
        """Register an agent as a callable tool."""
        default_params = {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The query or task to send to the agent",
                },
            },
            "required": ["query"],
        }
        self._tools[name] = ToolDefinition(
            name=name,
            description=description,
            tool_type=ToolType.AGENT,
            parameters=parameters or default_params,
            agent_config={"agent_name": agent_name},
            context_transform=context_transform,
            **kwargs,
        )

    def register_client_tool(
        self,
        name: str,
        description: str,
        parameters: dict | None = None,
        **kwargs,
    ):
        """Register a tool the runtime announces but does not execute.

        The call itself is the product: it reaches consumers live through
        AgentRuntime.run's on_event ({"type": "tool_call", ...}) and afterwards
        through AgentRunResponse.steps (action / action_input). What the call
        means is the consumer's business, not the runtime's — which is why this
        is 'client' and not 'ui'.

        With nobody listening, a client tool is a silent no-op. That is correct:
        the runtime's job is to announce it and record the call.
        """
        self._tools[name] = ToolDefinition(
            name=name,
            description=description,
            tool_type=ToolType.CLIENT,
            parameters=parameters or {"type": "object", "properties": {}},
            **kwargs,
        )

    def register_integration_tool(
        self,
        name: str,
        manifest,
        action,
        connection: str,
        resolver=None,
        permitir_internos: bool = True,
        **kwargs,
    ):
        """Registra una acción de integración como tool invocable.

        El nombre lo compone quien llama como `<slug>_<accion>` — con guion
        bajo, no punto: OpenAI y Anthropic validan los nombres de función
        contra `^[a-zA-Z0-9_-]{1,64}$` y un punto hace 400 la request entera.

        Las credenciales NO se capturan acá: se resuelven en cada `execute`
        desde el bundle de la corrida. El registro es por agente, el bundle
        es por corrida, y mezclarlos filtraría credenciales entre corridas.
        """
        self._tools[name] = ToolDefinition(
            name=name,
            description=action.description,
            tool_type=ToolType.INTEGRATION,
            parameters=action.tool_parameters(),
            requires_approval=action.mutates,
            timeout_seconds=action.timeout_seconds or manifest.defaults.timeout_seconds,
            integration_config={
                "slug": manifest.slug,
                "action": action.name,
                "connection": connection,
                "manifest": manifest,
                "action_spec": action,
                "resolver": resolver,
                "permitir_internos": permitir_internos,
            },
            **kwargs,
        )

    async def execute(self, tool_name, arguments, context=None) -> dict:
        if not self._guards:
            return await self._execute(tool_name, arguments, context)

        call: Callable[..., Awaitable[dict]] = self._execute
        for guard in reversed(self._guards):
            call = _bind_guard(guard, call)
        return await call(tool_name, arguments, context)

    async def _execute(self, tool_name, arguments, context=None) -> dict:
        tool = self.get(tool_name)
        if not tool or tool.hidden:
            return {"error": f"Tool '{tool_name}' not found"}
        if tool.rate_limit and not self._check_rate_limit(tool_name, tool.rate_limit):
            return {"error": f"Rate limit exceeded for '{tool_name}'"}
        if tool.tool_type == ToolType.INTERNAL and tool.handler:
            if getattr(tool.handler, "wants_run_context", False):
                # El context de la corrida viaja *al lado* de los argumentos,
                # nunca dentro: los args se persisten en la traza (ver `tool_fn`
                # en runtime/engine.py) y una credencial ahí queda escrita en
                # disco. Se descarta un argumento del modelo con este nombre —
                # si colisionara, Python levantaría TypeError y se caería la
                # llamada entera, y de paso el modelo no puede inyectar context.
                arguments = {k: v for k, v in arguments.items() if k != "_run_context"}
                return await tool.handler(_run_context=context or {}, **arguments)
            return await tool.handler(**arguments)
        if tool.tool_type == ToolType.CLIENT:
            # Announced, not executed. {"ok": True} is the only honest answer:
            # ReAct needs an observation to continue, the model already wrote the
            # arguments, and the runtime cannot know whether a consumer listened.
            return {"ok": True}
        if tool.tool_type.value.startswith("mcp_"):
            server_name = tool.mcp_config["server"]
            client = self._mcp_clients.get(server_name)
            if not client:
                return {"error": f"MCP server '{server_name}' not connected"}
            return await client.call_tool(tool.mcp_config["tool_name"], arguments)
        if tool.tool_type == ToolType.AGENT:
            if not self._runtime:
                return {"error": "AgentRuntime not set — cannot execute agent tool"}
            agent_name = tool.agent_config["agent_name"]
            query = arguments.get("query", "")
            session_id = (context or {}).get("session", "")
            transform_ctx = None
            if tool.context_transform and tool.context_transform.strip():
                try:
                    import json as json_mod

                    from jinja2 import BaseLoader
                    from jinja2.sandbox import ImmutableSandboxedEnvironment

                    # Sandbox: `context_transform` viene del manifiesto (SSTI).
                    env = ImmutableSandboxedEnvironment(loader=BaseLoader())
                    # Quote bare dict keys: {score: ...} -> {'score': ...}
                    fixed_transform = re.sub(
                        r"(?<=[{,])\s*(\w+)\s*:",
                        lambda m: f" '{m.group(1)}':",
                        tool.context_transform,
                    )
                    tpl_str = "{% set result = " + fixed_transform + " %}{{ result | tojson }}"
                    template = env.from_string(tpl_str)
                    rendered = template.render(data=_DotDict(arguments))
                    transform_ctx = json_mod.loads(rendered)
                except Exception as exc:  # noqa: BLE001  (una tool que revienta degrada su llamada, nunca la corrida)
                    return {"error": f"Context transform failed: {exc}"}
            # Las claves `_` son del runtime (`_budgets_override`, `_provider_override`): el
            # transform usa argumentos del modelo y no puede ponerlas.
            if isinstance(transform_ctx, dict):
                transform_ctx = {
                    k: v
                    for k, v in transform_ctx.items()
                    if not (isinstance(k, str) and k.startswith("_"))
                }
            from astromesh.errors import BudgetExceededError
            from astromesh.orchestration.swarm import CLAVE_HANDOFFS, CLAVE_PEDIDO, handoffs_de

            # El hijo hereda el contador que puso el runtime (context de la tool,
            # `Agent.run`), +1 si es un handoff del swarm. El VALOR del argumento
            # no se lee: lo puede escribir el modelo, y bajarlo saltearía el tope.
            handoffs = handoffs_de((context or {}).get(CLAVE_HANDOFFS)) + (
                1 if CLAVE_HANDOFFS in arguments else 0
            )
            if handoffs:
                transform_ctx = {**(transform_ctx or {}), CLAVE_HANDOFFS: handoffs}
            parent_trace_id = (context or {}).get("trace_id")
            from astromesh.integrations.propuestas import CLAVE_PROPUESTAS
            from astromesh.runtime.uso_subagentes import CLAVE_USO_SUBAGENTES

            lista = (context or {}).get(CLAVE_PROPUESTAS)
            try:
                resultado = await self._runtime.run(
                    agent_name,
                    query,
                    session_id=session_id,
                    # La memoria del hijo va en una sesión propia: en la de la persona
                    # duplicaba cada turno (el hijo guardaba el suyo y el padre el mismo).
                    # Pendientes y traza siguen en `session_id`: son de la persona.
                    memoria_session=f"{session_id}::{agent_name}",
                    # Del swarm: lo que el destino guarda es el pedido, no la transcripción.
                    query_memoria=(
                        arguments[CLAVE_PEDIDO]
                        if isinstance(arguments.get(CLAVE_PEDIDO), str)
                        else None
                    ),
                    context=transform_ctx,
                    parent_trace_id=parent_trace_id,
                    connections=(context or {}).get("connections") or {},
                    # `query` lo escribió el MODELO que llamó esta tool, no la
                    # persona. Con el mismo session_id que la corrida humana, un
                    # sub-agente podría auto-confirmarse un pendiente con un "si"
                    # que él mismo redactó (o uno que un documento le sopló vía
                    # prompt injection). Ver Agent.run.
                    desde_humano=False,
                    # La lista de propuestas de la corrida que llamó: lo que el hijo
                    # proponga sale en la respuesta de ESA corrida, con `via`
                    # (`Agent.run`). Un motivo (str) —el padre no podía proponer—
                    # no se hereda: el hijo recibe el suyo, como antes de 0.61.0.
                    propuestas_padre=lista if isinstance(lista, list) else None,
                    # El acumulador de uso del run raíz (lo pone `tool_fn` en
                    # runtime/engine.py): el costo del hijo se factura en el raíz.
                    uso_subagentes=(context or {}).get(CLAVE_USO_SUBAGENTES),
                )
            except BudgetExceededError as exc:
                # El presupuesto de un sub-agente (`on_exceed: fail`) es un fallo de
                # esta tool, no de la corrida que lo llamó: su gasto ya quedó en el
                # acumulador y el padre chequea su propio presupuesto.
                return {"success": False, "error": str(exc)}
            # La observación vuelve al modelo que llamó esta tool y se `str()`-ifica
            # ENTERA dentro de su historia (`ReActPattern`, orchestration/patterns.py).
            # El resultado de un agente trae `steps` y `trace`, o sea el prompt y la
            # respuesta de cada llamada del hijo: medido en ~13k tokens de entrada por
            # llamada, que el que preguntó paga en cada vuelta siguiente de su propio
            # loop. Al que pregunta sólo le sirve la respuesta.
            #
            # No se pierde nada observable: `Agent.run` emite la traza del hijo al
            # collector por su cuenta (runtime/engine.py, el `finally` de `run`), y el
            # span `tool.call` del padre ya guarda un `str()` del resultado truncado a
            # 5.000 caracteres.
            # `or` y no `get(..., default)`: un modelo que razona y no escribe
            # nada deja `answer` en "" (providers/openai_compat.py), y el padre
            # recibiría `{'answer': ''}`, que no le dice nada. Antes al menos
            # veía los `steps` del hijo.
            observacion = {
                "answer": resultado.get("answer") or "(el sub-agente no devolvió respuesta)"
            }
            for clave in ("data", "data_error"):
                if clave in resultado:
                    observacion[clave] = resultado[clave]
            return observacion
        if tool.tool_type == ToolType.A2A:
            # Agente A2A remoto (astromesh/integrations/a2a.py). El handler es el
            # estado de la tool (RemoteAgent + pendientes por sesión) y nunca
            # levanta: un remoto caído vuelve como observación.
            return await tool.handler(arguments, context)
        if tool.tool_type == ToolType.INTEGRATION:
            from astromesh.integrations import errors as integration_errors
            from astromesh.integrations.executor import HttpActionExecutor

            config = tool.integration_config or {}
            resolver = config.get("resolver")
            bundle = (context or {}).get("connections") or {}
            connection_name = config["connection"]
            resolved = resolver.resolve(connection_name, bundle) if resolver is not None else None
            if resolved is None:
                return {
                    "success": False,
                    "data": None,
                    "metadata": {"error_kind": integration_errors.CREDENTIAL_MISSING},
                    "error": (
                        f"la conexión '{connection_name}' no está configurada para la "
                        f"integración '{config['slug']}'"
                    ),
                }
            result = await HttpActionExecutor().execute(
                config["manifest"],
                config["action_spec"],
                arguments,
                resolved,
                agent_name=(context or {}).get("agent", ""),
                session_id=(context or {}).get("session", ""),
                # Sólo la clave `caller_context` del dict de la corrida (el
                # engine la llena con `_public_caller_context`), NUNCA el dict
                # entero: ése trae `connections` y `secrets`, y un handler del
                # catálogo no tiene por qué ver las credenciales de la corrida.
                # Las claves `_` se vuelven a filtrar acá por si alguien arma el
                # dict sin pasar por el engine: `_provider_override` lleva una
                # API key y `_nexus_run_token` una credencial.
                # Fijado por tests/test_caller_context_engine.py.
                caller_context={
                    k: v
                    for k, v in ((context or {}).get("caller_context") or {}).items()
                    if not k.startswith("_")
                },
                permitir_internos=config.get("permitir_internos", True),
            )
            return result.to_dict()
        return {"error": f"Unsupported tool type: {tool.tool_type}"}

    def get(self, name: str) -> ToolDefinition | None:
        """La tool registrada con ese nombre, o None.

        Existe porque el gate de confirmación necesita leer `needs_confirmation`
        antes de ejecutar, y meter la mano en `_tools` desde el engine ata dos
        clases por su representación interna.
        """
        return self._tools.get(name)

    @property
    def necesita_preparar(self) -> bool:
        """Si alguna tool a2a espera la descripción de su card, o alguna tool interna
        (`remember`) espera que su handler la prepare."""
        return any(
            (t.tool_type == ToolType.A2A and getattr(t.handler, "describir", False) is True)
            or (t.tool_type == ToolType.INTERNAL and getattr(t.handler, "pendiente", False) is True)
            for t in self._tools.values()
        )

    async def preparar(self, permitidas: Collection[str] | None = None) -> None:
        """Antes de leer los schemas de una corrida: las tools a2a sin `description`
        en el YAML la toman de la card del remoto (una vez; no levanta), y las tools
        con handler `pendiente` (`remember`) se preparan con `preparar_tool`. Una tool
        fuera de `permitidas` no llega al modelo: no se le pide la card."""
        for name, tool in list(self._tools.items()):
            if permitidas is not None and name not in permitidas:
                continue
            if tool.tool_type == ToolType.A2A and getattr(tool.handler, "describir", False):
                await tool.handler.describir_desde_card(tool)
            elif (
                tool.tool_type == ToolType.INTERNAL
                and getattr(tool.handler, "pendiente", False) is True
            ):
                await tool.handler.preparar_tool(tool)

    def plazo_a2a(self) -> float | None:
        """El `policy.timeout` más largo de las tools a2a (lo que puede durar una
        llamada en vuelo), o None si no hay ninguna."""
        plazos = [
            float(t.handler.policy.timeout)
            for t in self._tools.values()
            if t.tool_type == ToolType.A2A and t.handler is not None
        ]
        return max(plazos) if plazos else None

    async def aclose(self) -> None:
        """Cierra los clientes de las tools a2a (sus conexiones HTTP). Idempotente."""
        for tool in list(self._tools.values()):
            if tool.tool_type == ToolType.A2A and tool.handler is not None:
                await tool.handler.aclose()

    def get_tool_schemas(self, permitidas: Collection[str] | None = None) -> list[dict]:
        schemas = []
        for name, tool in self._tools.items():
            if tool.hidden or (permitidas is not None and name not in permitidas):
                continue
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
            )
        return schemas

    async def register_mcp_server(self, server_name: str, client) -> int:
        """Register all tools from an MCP server."""
        self._mcp_clients[server_name] = client
        tools_registered = 0
        for tool_info in client.get_tools():
            self._tools[tool_info.name] = ToolDefinition(
                name=tool_info.name,
                description=tool_info.description,
                tool_type=ToolType.MCP_HTTP,
                parameters=tool_info.parameters,
                mcp_config={"server": server_name, "tool_name": tool_info.name},
            )
            tools_registered += 1
        return tools_registered

    async def register_builtin(self, name: str, config: dict | None = None):
        """Register a built-in tool by name from the catalog."""
        from astromesh.tools import ToolLoader

        loader = ToolLoader()
        loader.auto_discover()
        instance = loader.create(name, config=config)
        await instance.validate_config(config or {})

        async def _handler(**arguments):
            from astromesh.tools.base import ToolContext

            ctx = ToolContext(agent_name="", session_id="", trace_span=None, cache={}, secrets={})
            result = await instance.execute(arguments, ctx)
            return result.to_dict()

        self.register_internal(
            name=instance.name,
            handler=_handler,
            description=instance.description,
            parameters=instance.parameters,
        )

    def _check_rate_limit(self, tool_name, rate_limit):
        if _HAS_NATIVE_RL and not os.environ.get("ASTROMESH_FORCE_PYTHON"):
            window = rate_limit.get("window_seconds", 60)
            max_calls = rate_limit.get("max_calls", 10)
            return _NATIVE_RATE_LIMITER.check(tool_name, window, max_calls)
        now = time.time()
        window = rate_limit.get("window_seconds", 60)
        max_calls = rate_limit.get("max_calls", 10)
        if tool_name not in self._call_counts:
            self._call_counts[tool_name] = []
        self._call_counts[tool_name] = [t for t in self._call_counts[tool_name] if now - t < window]
        if len(self._call_counts[tool_name]) >= max_calls:
            return False
        self._call_counts[tool_name].append(now)
        return True


def _bind_guard(
    guard: ToolGuard, nxt: Callable[..., Awaitable[dict]]
) -> Callable[..., Awaitable[dict]]:
    async def call(tool_name, arguments, context=None):
        return await guard(nxt, tool_name, arguments, context)

    return call
