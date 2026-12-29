# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Una corrida puede llevar la clave Shockfront del tenant en `connections.shockfront.api_key`.
  Esa clave gana sobre `SHOCKFRONT_KEY` solo durante esa corrida, también en `memory.shared`,
  y no queda en el cliente compartido del pool. Si el bundle no la trae, se lee
  `connections.yaml`. Una cadena y un paso tool del workflow reciben el mismo
  bundle, sin guardarlo en el trigger persistido ni en los argumentos de la tool.

### Fixed

- Un equipo ADK `swarm` sin `entry_agent` y sin `agents` levanta `ValueError`, no `IndexError`.

### Changed

- `docs/DEBT.md` deja de decir que `source: shockfront` no salió en una release y que
  `gw.shockfront.ai` no existe. La fuente salió en 0.76.0 y el endpoint por defecto responde.
  Sigue abierto el chequeo con un proveedor real.
- `AGENTS.md`, `CLAUDE.md` y `CONTRIBUTING.md` distinguen la rama por defecto de GitHub
  (`main`) de la rama de integración (`develop`). `ecosystem.ts` pasa el core a 0.77.0, y las
  tablas de `docs/ECOSYSTEM_DEPENDENCIES.md` vuelven a las versiones actuales.

### Added

- `spec.budgets` en el YAML del agente: `max_tokens`, `max_cost_usd`, `max_duration_s` y
  `on_exceed` (`stop_gracefully` por defecto, `summarize`, `fail`). El gasto de los sub-agentes
  cuenta en vivo y ellos heredan lo que queda (puede ser 0) y el `on_exceed` más estricto. El
  control plane puede endurecer los techos por corrida con `budgets_override` o la clave
  `_budgets_override` del context: `min` por límite y nunca un `on_exceed` más laxo (aflojarlo
  exige `allow_on_exceed_override=True` desde código Python). La clave no llega al context del
  agente. Valores fuera de rango son `400`.
- `loop_signals` (`budget_exceeded`, `stop`, `pause_for_approval`, `phase_change`) en el resultado,
  en eventos `loop_signal` del span `agent.run`, en `AgentRunResponse` (junto con `budget`) y en el
  `done` del WebSocket. `on_exceed: fail` levanta `BudgetExceededError` (HTTP 422,
  `error: budget_exceeded`, con `usage` también en workflows y sin `partial_summary`). Sin
  `budgets` ni override no hay cortes nuevos.
- CI corre la suite de `astromesh-adk` y falla si la cobertura de `astromesh_adk` baja de 77%.
- Forge ofrece `shockfront` en la lista de fuentes de un candidato de modelo. Al elegirlo,
  se sacan el modelo y el endpoint de arranque de Ollama, para que el alias y el endpoint
  por defecto queden a cargo del autor y del runtime.
- Las llamadas a modelos de una corrida mandan `X-Shockfront-Session` cuando el
  provider habla con Shockfront (`source: shockfront`, o un `openai_compat` con
  `X-Shockfront-Key`). El valor es el `session_id` de la corrida; un id que el
  header no acepta viaja como `sha256-` más su digest. Fuera de una corrida el
  header no se manda.
- Guard externo de tools: `AgentRuntime.add_tool_guard(guard, agent=None)` envuelve
  `ToolRegistry.execute` sin que el llamador lea `_agents` ni `_tools`. El guard se
  reinstala cuando `reload` o `deploy_agent` reemplazan un agente, y
  `attach_tool_registry` lo aplica al registry de los pasos `tool` de workflows.
  `AgentRuntime.tool_registry(name)` y `Agent.tools` son el acceso público al registry.
- `ASTROMESH_INTEGRATIONS_DIR` (sin definir por defecto): directorio opcional del operador con
  manifests de integración, mismo formato que `catalog/`. `IntegrationCatalog.discover()` acepta
  `extra`. Lo incluido gana (un slug repetido se saltea con error), no se aceptan acciones con
  `handler` y los directorios `..data`/`..<fecha>` de un ConfigMap de Kubernetes se ignoran.
  Sin la variable el catálogo no cambia.
- `ASTROMESH_TRACES` (on by default): `0`/`false`/`no`/`off` stops retaining run traces. No finished
  trace is handed to a collector, OTLP included, so `/v1/traces` answers an empty list, and channel
  messages are no longer buffered for replay in `GET /v1/channels/events`. The trace in the response
  of a run and the metrics do not change. An unrecognised value also turns traces off, with a
  warning at startup. Not covered: the run state of workflows and of agents with `spec.chain`,
  which keeps the full result of each step, trace included.

### Fixed

- `InternalCollector` kept every trace in its index after evicting it from the deque, so memory grew
  until the process restarted. The entry now leaves with its trace, unless a newer trace with the
  same `trace_id` replaced it.

## [v0.77.0] - 2026-12-11

### Added

- `memory.shared` en el schema del agente (`vscode-extension/schemas/agent.schema.json`, igual
  que el parser; `extract` queda fuera) y su página de documentación (Shared Memory (Shockfront)),
  con un test que exige que cite `DEFAULT_SNIPPET` tal cual. `remember` responde
  `rejected: <código>` cuando Shockfront rechaza sin nombrar una regla (antes `rejected: None`).
- Sección opcional `memory.shared` (`source: shockfront`) en el YAML del agente, con validación
  estricta de claves (`astromesh.memory.shared.config.parse_shared_config`). Errores tipados
  `SharedMemory*` en `astromesh.errors`, uno por código de `/memory/v1`. Cliente async de
  `/memory/v1` (`ShockfrontMemoryClient`, `subject_wire`, `session_wire`).
  Búsqueda agrupada por nivel (`rules`, `facts`, `knowledge`, `preferences`, `episodes`) con
  `confidence`/`source`/`confirmations` por ítem, escritura con estado `reinforced`, y la clave
  `memory.shared.extract` reservada (error "available in a later release").
  Lectura de `memory.shared` en `MemoryManager.build_context` (`SharedMemory`): una búsqueda por
  entrada de `read`, resultado agrupado por nivel (`context["shared"]`) y sin reglas repetidas,
  sujeto con hash `h1:`/`s1:`, y `on_unavailable` `open` (con 30 s de pausa tras una caída) o
  `closed` (`SharedMemoryUnavailableError`).
  Variable `shared_memory` en los prompts, agrupada por nivel (`rules`, `facts`, `knowledge`,
  `preferences`, `episodes`; sólo en agentes con `memory.shared`, y el llamador no puede
  pisarla), con un snippet por defecto (`astromesh.memory.shared.render.DEFAULT_SNIPPET`) que
  marca lo pendiente de revisión, separa las reglas vigentes ("Rules (follow them):") de las
  propuestas en cuarentena ("Proposed rules (pending review, not in force):"), presenta los demás
  grupos como datos de referencia y no instrucciones, deja cada ítem en un renglón (filtro
  `oneline`: un recuerdo con saltos de línea no puede fingir un encabezado) y muestra el contenido
  de un tipo `json` como JSON compacto (filtro `compact_json`); las reglas siempre llegan al contexto del turno aunque la
  plantilla no las pida (nunca al system prompt, así el caché no cambia). Con `closed` la corrida
  falla con `SharedMemoryUnavailableError` y `/v1/agents/{name}/run` responde 503
  `shared_memory_unavailable` (con `reason`); el WebSocket manda el mismo `error`. Los clientes de
  la memoria compartida se cierran al apagar y al reemplazar un agente. Cualquier error de httpx
  cuenta como memoria no disponible, así `open` nunca rompe una corrida.
  Tool `remember` (con `memory.shared.remember_tool: true`) para que el agente escriba en la
  memoria de Shockfront: su enum de tipos sale de los tipos escribibles de `GET /types`, que se
  piden en el primer uso y se refrescan cada 5 minutos (si el pedido falla, la tool queda como
  estaba y se reintenta a los 30 s; nunca rompe una corrida). Resultados `stored (active)`,
  `stored (pending review)`, `stored (reinforced)` y `rejected: <regla>`; los errores vuelven
  como observación, también con `on_unavailable: closed`. Un agente que ya tiene una tool
  `remember` queda en `draft`, y `permissions` puede negarla. `ToolDefinition.hidden` registra una
  tool sin ofrecerla ni ejecutarla. Una regla sólo se muestra como vigente con `status: active`;
  cualquier otro estado va a "Proposed rules".

### Fixed

- `memory.shared`: un ítem con `content` que es cualquier valor JSON (número, booleano, `null`)
  ya no rompe toda la lectura; el prompt lo muestra como JSON (`42`, `true`, `null`). La memoria
  compartida no llega a la traza: en el span `llm.complete`, `prompt` e `input_messages` llevan
  `[shared memory: N items]` en lugar del bloque (al modelo le llega entero), y una llamada a
  `remember` queda en `tool_args` y `tool_calls` como `{type, key_present, content_chars}`, sin
  contenido ni clave. `remember` pide sesión para un tipo con `approval: review` (como el
  edge) sin hacer la request. Aviso al cargar si `memory.shared.endpoint` es `http://` a un host
  que no es local (la clave viajaría sin cifrar), y el aviso de `memory.shared` sin `read` ni
  `remember_tool` dice ahora que sólo se leen las reglas.
- `memory.shared`: la traza también tapa los ítems cuando la plantilla los lee como
  `memory.shared` (no sólo como `shared_memory`).
- La duración de un span de tracing (`duration_ms`) se mide con un reloj monótono de alta
  resolución (`time.perf_counter`) en lugar de `time.time()`. En Windows el reloj de pared avanza
  de a 15,6 ms, así que un span rápido medía 0 ms y las métricas de latencia (`agent` y `llm`)
  reportaban cero; un ajuste de hora además podía dar duraciones negativas. `start_time` y
  `end_time` siguen siendo marcas de hora de pared.

## [0.76.1] - 2026-12-01

### Fixed

- **Seguridad:** la llave BYOK de un agente cadena ya no queda guardada en el estado del workflow.
  `/v1/agents/{name}/run` con `X-Astromesh-Provider-Name` / `X-Astromesh-Provider-Key` sobre un
  agente con `spec.chain` ahora responde `400 provider_override_not_allowed` ("A per-request
  provider override is not supported for chain agents.") antes de crear el run; antes la llave
  viajaba en `trigger.context._provider_override`, la persistía el store del workflow (incluido
  `store_pg`) y la devolvía `GET /v1/workflows/runs/{run_id}`, sin que el override se usara. Como
  defensa en profundidad, el trigger de una cadena no lleva claves `_` reservadas del runtime y
  `WorkflowEngine.run` descarta `_provider_override` del `context` del trigger venga de donde venga.

## [0.76.0] - 2026-12-01

### Added

- Fuente `shockfront` (`ShockfrontProvider`; `source: shockfront` en el YAML del agente y
  `type: shockfront` en `providerRef`, donde `models: [<alias>]` es obligatorio en la práctica):
  un alias del catálogo de Shockfront por
  `/managed/v1` (default `https://gw.shockfront.ai/managed/v1`), con `X-Shockfront-Key` desde
  `SHOCKFRONT_KEY` (o `api_key`/`api_key_env`), costo estimado 0 (el presupuesto lo aplica
  Shockfront) y `model` obligatorio (sin alias no se construye; nunca cae a `gpt-4o`). No acepta
  `headers`. Un bloqueo del firewall (403 `shockfront_blocked`, incluido `edge.policy_unavailable`:
  falla cerrado) lanza `ProviderBlockedError` con la regla, también antes del stream; el corte a
  mitad de stream (`shockfront-cut`) también, sin regla. Una falla del proveedor a mitad de stream
  (`shockfront-upstream-error`) es un `ModelProviderError` común (`model_provider_stream_error`),
  elegible para fail-over. Los códigos `managed.*` y `edge.unauthorized` traen un hint de qué
  arreglar, sin la llave. `OpenAICompatProvider` suma tres puntos de extensión sin cambio de
  comportamiento: `provider_label`, `_raise_for_status` y `_check_stream_chunk`. Un bloqueo no cae al fallback directo.
- `ProviderBlockedError` (`code: model_provider_blocked`, lleva `rule`): un proveedor rechazó el
  pedido por política. `ModelRouter.route` lo trata como final para cualquier fuente que lo
  lance: no prueba el siguiente candidato (un fallback directo saltaría el firewall) ni suma al
  circuit breaker, y en el camino `provider_override` se propaga sin envolver.
- Un 403 de la fuente `shockfront` cuyo cuerpo no se puede leer ni parsear pero que trae el header
  `x-shockfront-request-id` del edge falla cerrado: `ProviderBlockedError` sin regla, con el
  request id en el hint. Sin ese header sigue siendo un error HTTP común.
- Un `ProviderBlockedError` en un paso de workflow o en un eslabón de `spec.chain` sube igual que
  `AgentRunTimeout`: no se reintenta (`retry`), no va a `on_error` (tampoco `continue`, ni en una
  rama `parallel`) y la corrida termina. `/v1/agents/{name}/run` por el camino de la cadena y
  `/v1/workflows/{name}/run` responden `403` con `rule`, como la corrida directa.

- El WebSocket del agente (`/v1/ws/agent/{name}`) acepta `connections` por mensaje, con la misma
  forma que `AgentRunRequest.connections` (objeto o `null`; otra cosa es un `error` y no corre), y
  las pasa a la corrida sin loguearlas, trazarlas ni devolverlas. El evento `done` suma `pendiente`
  (`{"tool", "argumentos"}` o `null`): la llamada gateada que la sesión deja esperando un "si" tras
  este turno.
- `confirm` vale en las tools `type: mcp`: lista nombres de `tools[]` (tal como los declara la
  ficha) que piden un "si" humano antes de cada llamada, con la misma compuerta que las
  integraciones (un pendiente por sesión; el turno `origen: humano` que confirma habilita la
  llamada idéntica una vez, un turno `agente` nunca). Una tool `writes: true` ahora vale también sin
  `mode: propose` si está en `confirm`: llama al servidor, detrás de la compuerta. `writes: true`
  sin `propose` y fuera de `confirm` sigue siendo un error de carga, igual que un nombre en
  `confirm` que no está en `tools[]`. `confirm` en un `mcp` ya no dispara el warning de "se ignora".
- Loopback opcional para servidores MCP locales: con `ASTROMESH_MCP_ALLOW_LOOPBACK=1` (exacto,
  leído en cada llamada) una tool `type: mcp` puede apuntar a `127.0.0.1`, `::1` o `localhost`
  (sólo si resuelve únicamente a esas dos). Existe para clientes locales como Orrery, que levanta
  su servidor MCP en `127.0.0.1` y lanza su runtime con la variable. Todo otro rango privado
  (`10/8`, `192.168/16`, `169.254.169.254`, el resto de `127/8`, `::ffff:127.0.0.1`) sigue
  bloqueado, y las integraciones (tools `api`) nunca reciben loopback, con o sin la variable. La
  variable vale para todo el proceso y cualquier puerto de loopback: es para un runtime local de
  un solo usuario (Orrery); nunca en despliegues compartidos/multi-tenant, donde la tool `mcp` de
  cualquier agente podría hacerle POST a servicios locales como la API del core u Ollama.

- Memoria conversacional `backend: sqlite` con `connection: {path: <archivo>}` (extra
  `astromesh[sqlite]`; sin él, el error nombra `pip install 'astromesh[sqlite]'`). Un backend por
  archivo, compartido por los agentes que lo declaran; las sesiones se separan por `session_id`. La
  conexión se abre en el primer uso (crea la carpeta) y `AgentRuntime.aclose()` la cierra. Ignora
  `ttl` (avisa si se declara). Es lo que necesita un runtime local sin Redis (Orrery) para que el
  "si" de la compuerta de confirmación llegue con el turno anterior: sin historial el modelo no
  tiene qué repetir y nada corre. El schema acepta `connection.path`.

### Changed

- `/v1/agents/{name}/run` responde 403 a un `ProviderBlockedError` (un bloqueo de Shockfront); el
  resto de `ModelProviderError` sigue en 502. El payload de error suma `rule` (el código de
  Shockfront, o `null` si no es un bloqueo) y el WebSocket manda
  `error: "model_provider_blocked"`, `hint` y `rule` (los mismos campos que el REST).
- `Agent.run` registra un `ProviderBlockedError` en INFO (`agent.run blocked by provider`, con
  agente, sesión y regla; sin traceback ni prompt) en vez de `agent.run failed` con traceback, y el
  episodio queda como `blocked` con la regla y sin la query, no como `error`.
- Al construir un agente, un router que mezcla candidatos `shockfront` y directos bajo
  `latency_optimized` o `round_robin` loguea un WARNING con agente, rol y estrategia (sin llaves):
  con esas estrategias un prompt bloqueado se puede reenviar y lo contesta el candidato directo. El
  agente carga igual; la documentación recomienda una estrategia que respete el orden.
- `/v1/agents/{name}/run` rechaza con `400 provider_override_not_allowed` los headers
  `X-Astromesh-Provider-Name` / `X-Astromesh-Provider-Key` (BYOK) cuando el agente tiene un
  candidato `shockfront` en algún rol: el override saltaría el firewall. Un agente sin `shockfront`
  los sigue aceptando. El WebSocket no arma override, así que no cambia. Si el runtime no puede
  decir si el agente es administrado, el override se rechaza igual (falla cerrado).
- `/v1/agents/{name}/run` descarta las claves con prefijo `_` del `context` del body (son del
  runtime: `_provider_override` lleva una API key y saltea los routers), salvo `_nexus_run_token`,
  que acuña Nexus. Y `Agent.run` lanza `ProviderOverrideNotAllowed` (400
  `provider_override_not_allowed` en la ruta) si recibe un `_provider_override` siendo un agente
  con candidato `shockfront`, venga de donde venga.
- `/v1/workflows/runs/{run_id}/resume`, `/approve` y `/reject` responden `403` con `rule` ante un
  `ProviderBlockedError`, como `/v1/workflows/{name}/run`.

### Fixed

- Una corrida que muere con un error genérico (no timeout ni bloqueo) ahora cierra la llamada
  gateada que dejó pendiente sin confirmar, igual que el timeout: la persona nunca vio el aviso, así
  que su "si" del turno siguiente ya no la habilita.
- El evento `tool_result` de una corrida ahora dice `ok: false` cuando la tool falló devolviendo
  `success: false` (p. ej. un servidor MCP que responde 500), no sólo cuando levanta.
- El provider `ollama` ya puede llamar tools. Devolvía los `tool_calls` crudos de Ollama
  (`{"id", "function": {"index", "name", "arguments": {...}}}`) y ReAct caía con `KeyError: 'name'`
  en la primera llamada; ahora `complete` y `stream` los entregan con la forma canónica de
  `openai_compat` (`{"id", "name", "arguments": <dict>}`), con un `id` generado si Ollama no lo
  manda. Además, los `tool_calls` que el patrón devuelve al modelo (con `arguments` como string
  JSON) se reescriben como objeto antes de mandarlos, porque la API nativa de Ollama rechaza el
  string con un 400 y la segunda vuelta del ciclo fallaba. `stream` ahora pasa `tools` convertidas
  y `CompletionChunk` suma `tool_calls` (vacío por defecto).

## [0.75.1] - 2026-11-23

### Fixed

- La imagen publicada (`fulfarodev/astromesh`, `Dockerfile` de la raíz) no traía `astromesh-glyph`:
  el extra `glyph` no resuelve con pip porque el paquete no está en PyPI (`[tool.uv.sources]` sólo
  aplica a `uv sync`). Todo agente con `spec.program` / `pattern: glyph` se descartaba al arrancar
  con «No module named 'astromesh_glyph'», también en el pool de Nexus. Ahora la imagen lo instala
  desde el monorepo, como `astromesh-node` y `astromesh-cli`; no tiene dependencias de runtime.

## [0.75.0] - 2026-11-04

### Added

- El provider OpenAI-compatible acepta `headers` (mapa nombre → valor) en el bloque `model` de un
  agente y en las entradas de `providers.yaml` (un `headers` del agente reemplaza el de la entrada
  completo, sin mezclar): se envían en cada request, para despliegues que exigen un header extra
  (llave de un gateway, id de tenant). Los valores aceptan `${VAR}` del entorno, con una expansión
  deliberadamente más estricta que la indulgente de otras secciones: una variable sin definir, aun
  dentro de `"Bearer ${TOKEN}"`, falla al construir el provider y el engine omite ese candidato.
  `Authorization`, `Content-Type`, `Content-Length` y `Host` están reservados (con cualquier
  capitalización) y dos nombres que sólo difieren en mayúsculas se rechazan. Los valores son
  credenciales y nunca aparecen en logs, trazas ni mensajes de error.

### Fixed

- `AgentRuntime.bootstrap()` carga `config/agents/*.agent.yaml` en orden alfabético. Antes seguía el
  orden del sistema de archivos, así que el orden de `_agents` (y de `GET /v1/agents`) cambiaba
  entre máquinas; en CI, un cambio del runner dejó primero a un agente con memoria Redis y cuatro
  tests de Glyph que toman «el primer agente» fallaron sin que cambiara el código.

### Added (Astromesh Forge)

- Forge 0.29.0 crea y edita tools `type: a2a`: el selector de tipo ofrece `a2a` a cualquier tool y el
  panel muestra un formulario con `card_url` (requerido), `auth` (ninguna, o el NOMBRE de la
  variable de entorno de la API key o del bearer, nunca el secreto), `policy` opcional
  (`max_bytes`, `timeout`, `accept_parts`, `allow_insecure_http`) y `description` opcional (si
  queda vacía, sale de la card del agente remoto). La validación replica la del core (https salvo
  `allow_insecure_http`, sin credenciales en la URL, `max_bytes` 1..16 MiB, `timeout` (0, 600],
  nombre de variable válido) y muestra los errores en el campo; un formulario inválido no se
  aplica. Un campo vacío no escribe su clave, y una tool a2a existente pasa por el formulario sin
  cambios. Cierra la deuda «Forge: crear herramientas a2a desde el selector».

### Fixed (Astromesh Forge)

- Forge 0.29.1: una `card_url` con un host entre corchetes que no es IPv6 (`https://[foo]/`,
  `https://[127.0.0.1]/`) pasaba la validación, y el core la rechaza como `urlsplit` de Python 3.12
  ("card_url no tiene host", el agente queda en draft). Ahora entre corchetes sólo vale IPv6, con
  zona opcional, o IPvFuture.

## [0.74.1] - 2026-10-20

### Changed

- El core usa `astromesh-a2a` 0.1.1 (extra `a2a>=0.1.1`): la descripción de la tool `type: a2a`
  sale del helper público `tool_description` en lugar de una copia local; el texto no cambia
  (remoto no confiable, nunca contestar una confirmación por el usuario).

## [0.74.0] - 2026-10-20

### Added (Backend)

- Tools `type: a2a`: un agente A2A remoto como herramienta, sobre `astromesh-a2a` (extra nuevo
  `astromesh[a2a]`, incluido en `all`). Claves: `card_url`, `auth` (`api_key_env` o `bearer_env`:
  el nombre de la variable, nunca el secreto), `policy` (`max_bytes`, `timeout`, `accept_parts`,
  `allow_insecure_http`), `description` (si falta, se arma con la card) y `rate_limit`. Sólo el host
  de `card_url` queda permitido; http se rechaza salvo `policy.allow_insecure_http: true`. La tool
  toma `{query}` y devuelve `{answer, status, task_id?, pending?}` con la salida remota envuelta como
  no confiable; un `input_required` queda pendiente por `(sesión, tool)` y la siguiente llamada de
  esa sesión lo contesta con `reply`. Corre siempre con origen agente. Un remoto caído o una tarea
  fallida vuelven como observación de error sin tumbar el run. El uso que informa el remoto (parte
  `data` `{"usage": {...}}`) va al span de la tool (`a2a.usage_remoto`), no a `usage.by_model`.
  Sin el extra, el agente queda en `draft` con "instalá astromesh[a2a]". Topes de política:
  `max_bytes` <= 16 MiB, `timeout` <= 600 s. `AgentRuntime.aclose()` cierra los clientes al apagar
  la API, y un `reload`/`deploy` cierra los del agente reemplazado tras una gracia (su `timeout`
  más largo).

- La imagen Docker (`fulfarodev/astromesh`) instala el extra `a2a`, así que un agente con tools
  `type: a2a` corre en el runtime pool de Nexus. Pausar o quitar un agente cierra sus clientes A2A
  (como `reload`), y el `usage` remoto descarta valores no finitos.

### Added (Astromesh ADK)

- `remote_a2a()`: un agente A2A remoto como runnable y como tool del ADK, extra
  `astromesh-adk[a2a]` (ver `astromesh-adk/CHANGELOG.md`).

### Added (Astromesh Forge)

- Tool `type: a2a` en el schema JSON de VS Code (`card_url` requerido; `auth` con exactamente una de
  `api_key_env`/`bearer_env`; `policy` con `max_bytes` 1..16 MiB, `timeout` (0, 600],
  `accept_parts`, `allow_insecure_http`; sin `parameters`) y en Forge: el tipo existe en
  `ToolConfig`, se conserva al editar (`card_url`, `auth` y `policy` sobreviven) y su `description`
  es opcional porque sale de la card. Como `api` y `mcp`, Forge no lo ofrece para una tool nueva.
  Docs: sección A2A en la guía de configuración y en Multi-agent Composition.

## [0.73.0] - 2026-10-19

### Added (Backend)

- `spec.skills` en el manifiesto del agente (`id`, `name`, `description` requeridos; `tags`,
  `examples`, `inputModes`, `outputModes` opcionales): el runtime las valida (una skill inválida se
  omite con warning y el agente carga igual) y `GET /v1/agents/{name}` las devuelve, para que Nexus
  y `astromesh-a2a` armen las Agent Cards A2A. El JSON schema de VS Code las declara, acepta
  `identity.name` y completa el enum de `type` de tool (`integration`, `api`, `mcp`).

- Campo `origen` (`"humano"` | `"agente"`, default `"humano"`) en `POST /v1/agents/{name}/run` y en
  los mensajes del WebSocket `/v1/ws/agent/{name}`. Pasa `desde_humano=(origen == "humano")` al
  runtime: un turno `agente` nunca confirma una acción gateada por `confirm`. Un valor inválido
  da 422 en REST y un evento `error` en WS (no cae en humano).

### Added (Astromesh Forge)

- Tipo `Skill` y `spec.skills` en `AgentConfig`.

### Fixed

- ADK: las llamadas remotas (`bind()`/`connect()`/`remote()`) declaran `origen: "agente"`, así que un
  nodo remoto ya no toma el "si" del modelo padre como confirmación humana (ver
  `astromesh-adk/CHANGELOG.md`).
- Sub-agentes (tools `type: agent`): corren en el trace del padre (el `context` de la tool ahora
  lleva `trace_id`) y su uso —todos los modelos, tokens y costo, a cualquier profundidad— se suma al
  run raíz: `usage` / `usage.by_model` de REST y del `done` del WS lo incluyen, y el trace raíz trae
  los de los hijos en `subagentes`. **Nexus pasa a facturarlo: los montos de runs con sub-agentes
  suben.** El `cost_limit` del padre cuenta lo que gastaron sus sub-agentes. Si el run raíz falla
  (no hay `usage` en la respuesta), el uso del hijo queda en el trace raíz que recibe el collector.

## [0.72.0] - 2026-10-19

### Added (Backend)

- `OpenAICompatProvider`: precio (`1.25 / 4.25` USD por 1M in/out, cache `0.15`) y etiqueta
  `meta` para Muse Spark Open (`meta/muse-spark-open`) vía OpenRouter, fuente
  openrouter.ai leída 2026-10-19. Sin la fila el costo era 0.0. Declarar con proveedor
  explícito `openai_compat` (el id lleva `/`).

## [0.71.0] - 2026-10-17

**Breaking for existing manifests.** Secciones que se aceptaban sin efecto ahora hacen algo:

- `orchestration.timeout_seconds` corta la corrida (HTTP 504 en REST y en
  `POST /v1/workflows/{name}/run`; evento WebSocket `error` con `error: "timeout"`). Valores de
  30-90 s cortan corridas con tools o modelos lentos; el timeout HTTP del provider es 120 s.
  Recomendado: >= 120 o quitar la clave. Los manifiestos y templates del repo pasan a 120.
- `permissions.allowed_actions`/`denied_actions` son una whitelist/blacklist de nombres
  **registrados** (`<slug>_<accion>` en integration/api/mcp, `kb_*` en bundles; comodines
  `fnmatch`); un nombre que no matchea deja esa tool afuera.
- `memory.semantic` sin `embeddings` no carga (`AgentConfigError`); cada backend pide su extra.
  `memory.episodic` (`postgres`) tambien se construye.
- `pattern: swarm` sin tools `type: agent` no carga.
- `permissions.filesystem/network/execution` y otras claves se ignoran con warning.
- `register_internal(...)` y `register_agent_tool(...)` con `permissions=` ahora levantan
  `TypeError` (se elimino `ToolDefinition.permissions`).
- Ahora tambien son `AgentConfigError` (antes cargaban sin efecto): `memory.semantic.backend`
  desconocido (incluido `in_memory`, que el schema del editor anunciaba); `memory.episodic.backend`
  distinto de `postgres` (por ejemplo `sqlite`, que producia Forge); falta `dimension`
  (`faiss`/`pgvector`/`qdrant`) o `connection.url` (`pgvector`/`postgres`); `timeout_seconds`
  string, `0`, negativo o bool; `permissions` que no es un dict o `allowed_actions`/
  `denied_actions` que no son una lista; un `prefetch` que nombra una tool que `permissions`
  deja afuera.
- `orchestration.timeout` (alias deprecado) tambien corta la corrida.
- API de Python: `SwarmPattern(agent_configs)` pasa a `SwarmPattern(workers, max_handoffs=3)`;
  `Agent(..., permissions=)` pasa a `permitidas=`; `get_tool_schemas(agent_permissions)` pasa a
  `get_tool_schemas(permitidas)` y **filtra por nombre de tool** (pasarle la lista de verbos
  vieja deja afuera todo lo que no matchee); `SemanticBackend.search` y
  `EpisodicBackend.recall` reciben `session_id=` (un backend propio tiene que aceptarlo).
- `memory.semantic` y `memory.episodic` son **por sesion**: la busqueda semantica y el recall
  de episodios filtran por `session_id` en la consulta del backend.
- Un sub-agente (tool `type: agent`, destino de swarm) guarda su memoria en la sesion
  `<session_id>::<agente>`, no en la de la persona.

### Added (Backend)

- Un episodio por corrida en `memory.episodic` (`MemoryManager.record_run`): resultado
  `ok|blocked|error|timeout`, tools llamadas, tokens y regla de guardrail; si se bloqueó la
  entrada se graba sin la query. Al prompt, `memory.semantic` llega como
  `{content, similarity, source}` (sin el vector) y `memory.episodic` sólo con episodios de la
  misma sesión (los 5 más recientes, filtrados en la consulta). La búsqueda semántica también
  es de la sesión.
- `permissions.allowed_actions`/`denied_actions` restringen de verdad: whitelist de nombres
  **registrados** con comodines `fnmatch`, `denied` gana, se aplica al ofrecer y al ejecutar.
  Un patrón sin match o un resultado sin tools avisa en el log; un `prefetch` que nombra una tool
  no permitida es `AgentConfigError`. Se elimina `ToolDefinition.permissions`
  (`get_tool_schemas` ahora recibe `permitidas`).
- `memory.semantic` (`chromadb` | `faiss` | `pgvector` | `qdrant`) y `memory.episodic`
  (`postgres`) se construyen desde el manifiesto (`build_semantic_memory`,
  `build_episodic_backend`); antes se declaraban y no hacían nada. `memory.semantic.embeddings`
  es obligatorio (mismo shape que el embedder de RAG, `rag.factory.build_embedder`); sin él, o
  sin el extra del backend (`astromesh[chromadb|faiss|qdrant|postgres|embeddings]`), el agente
  queda en `draft` con `AgentConfigError`. `dimension` obligatorio en `faiss`/`pgvector`/
  `qdrant`, `connection.url` en `pgvector` y `postgres`. Un backend que falla en runtime
  (`initialize`, búsqueda, `recall`, `store`) se loguea y la corrida sigue sin esa memoria; la
  escritura semántica ya no depende de tener memoria conversacional. `sales-qualifier` deja de
  declarar `memory.semantic`.

### Changed

- La compuerta de confirmación vive en `runtime/confirmacion.py` (`gate`, `aviso_confirmacion`,
  `con_aviso`) para reusarla desde el ADK; sin cambio de comportamiento.
- `orchestration.timeout_seconds` corta la corrida: `AgentRunTimeout`, HTTP 504
  `{"error": "timeout", "agent", "timeout_seconds"}` y evento WebSocket `error` con
  `error: "timeout"`; deja un episodio `timeout` y cierra la confirmación pendiente. Valor
  inválido (<= 0, bool, no numérico) es `AgentConfigError`. `timeout` es un alias deprecado. Una tool en vuelo se cierra con
  `tool_result` `{ok: false, cancelled: true}`; los workflows/cadenas (incluidas las ramas `parallel`) dejan subir el timeout sin reintentarlo,
  y `POST /v1/workflows/{name}/run` responde 504.
- **`pattern: swarm` hace handoff real.** Los agentes destino son las tools `type: agent` del
  manifiesto (sin ninguna, `AgentConfigError`, como `supervisor`); pasar el control = llamar a
  esa tool, y si el destino contesta, su respuesta **es la respuesta final** (no vuelve al que
  delegó); un error del destino (rate limit, permiso, `confirmacion_requerida`...) vuelve al
  modelo como cualquier resultado de tool. El destino recibe la historia de la conversación
  (acotada) en su `query` y guarda en su memoria sólo el pedido. `orchestration.max_handoffs` (entero >= 1, default 3) corta las cadenas: el
  contador lo lleva el runtime al agente hijo (todo sub-agente lo hereda; un `_handoffs` escrito
  por el modelo o un valor inválido en el context de la corrida no lo bajan) y, al llegar al
  tope, ya no se ofrecen ni se ejecutan handoffs. Ahora además lee el historial, recibe
  `prompts.context` como mensaje y respeta el tope de resultados de tools; ya no agrega un
  system propio ni interpreta JSON `{"handoff": ...}`. `ciclo_de_tools` gana `finales`.
  `SwarmPattern(workers, max_handoffs=3)` reemplaza a `SwarmPattern(agent_configs)`.

### Fixed

- Un handoff de swarm con memoria conversacional compartida duplicaba la historia en cada
  turno (el destino guardaba la transcripcion entera como turno del usuario en la sesion de la
  persona). Ahora los sub-agentes guardan en `<session_id>::<agente>` y sólo el pedido; la
  transcripcion que recibe el destino omite contenidos vacios, suma el mensaje actual y se
  acota (`TRANSCRIPCION_MAX_TURNOS=20`, `TRANSCRIPCION_MAX_CHARS=8000`).
- `memory.semantic` traia respuestas de otras sesiones del mismo agente al prompt; ahora
  `search` filtra por `session_id` en cada backend (`pgvector`, `chromadb`, `qdrant`, `faiss`).
- `memory.episodic` leia los 50 episodios mas nuevos del agente y despues filtraba por sesion:
  con trafico, la sesion quedaba vacia. `PGEpisodicBackend.recall` filtra por
  `context->>'session_id'` en SQL y trae los 5 mas nuevos de la sesion.
- Un error antes de los guardrails de entrada grababa la query sin filtrar en el episodio;
  ahora se graba sin query, como un bloqueo de entrada.
- `QdrantSemanticBackend.search` usa `query_points` (qdrant-client 1.13+ quito `search`).

### Changed (Docs)

- docs-site documenta lo que core 0.71 aplica: `permissions`, memoria semantica/episodica,
  `swarm` con `max_handoffs`, `timeout_seconds` (504), el bloque "Breaking since core 0.71.0",
  la confirmacion/`mode="propose"` en local del ADK (con el limite de sub-agentes remotos) y la
  persistencia de `blocked`/`guardrail` y el estado `timeout` en Nexus 0.26.13.
- El tutorial first-agent, docker-single, `CONFIGURATION_GUIDE` y `WHATSAPP_INTEGRATION` usan
  `timeout_seconds: 120`; la memoria semantica/episodica figura como de la sesion, la memoria
  de un sub-agente en `<session_id>::<agente>`, y el bloque "Breaking since core 0.71.0" lista
  todas las nuevas fallas de carga y los cambios de API de Python.

### Changed (Config)

- Manifiestos y templates del repo al dia con las secciones aplicadas: `timeout_seconds` >= 120,
  `allowed_actions` con nombres reales, `permissions` sin claves inertes, `embeddings` en los
  templates con `memory.semantic`; el schema del editor (`agent.schema.json`) refleja las
  secciones nuevas (`denied_actions`, `max_handoffs`, backends semanticos, `episodic`).

### Changed (Release coordination)

- **astromesh-adk 0.5.0**: al día con core 0.70.0 — guardrails aplicados en corridas locales con
  el `GuardrailsEngine` del core (`RunResult.blocked`/`guardrail`), modelos por rol, topes de
  resultados de tools, `context_window`, `kb_tools()`, pattern desconocido = `AgentConfigError`.
  Ver `astromesh-adk/CHANGELOG.md`.
- **astromesh-cli 0.4.0**: `astromeshctl eval`, `run` muestra bloqueos y propuestas, plantilla de
  agente con guardrails/`context_window`/knowledge. Ver `astromesh-cli/CHANGELOG.md`.
- Ambos suben el piso de `astromesh` a `>=0.70.0`. `astromesh-node` no cambia (su lock registra
  astromesh-cli 0.4.0).

### Added (Astromesh Forge)

- **La consola muestra lo que devuelve `/run` desde core 0.70.0:** un rechazo de guardrail
  (`blocked` + regla, dirección y motivo) ya no parece una respuesta normal; las escrituras
  propuestas (`propuestas`, sin ejecutar) se listan bajo la respuesta; los tokens cacheados
  y el consumo por modelo/rol (`usage.by_model`) aparecen en la burbuja y en la barra de
  resumen.
- **Editores mínimos para secciones de core que Forge no tocaba:** modelos por rol
  (`model.default` + `model.roles`, con candidatos y estrategia por rol, y conversión desde
  `primary`/`fallback`), `providerRef` y `context_window` por candidato, `prompts.context`,
  el patrón `glyph` (+ `program`), `orchestration.stages`, `max_tool_result_tokens` y
  `role_map`, y `prefetch`/`output_schema`/`chain` como YAML. Lo que no tiene editor viaja
  intacto: un test de ida y vuelta con un manifiesto completo lo fija. Forge → 0.27.0.
  (`astromesh-forge`)

### Fixed (Astromesh Forge)

- **Forge abre agentes con `model.default` + `model.roles`** (el shape de core 0.29+, Cortex y
  Nexus) sin romper el canvas ni el wizard; el canvas edita los candidatos de `default` y
  conserva los roles.
- **Guardar desde el canvas ya no pierde datos:** los bloques de modelo conservan
  `context_window`, `timeout`, `api_key_env`, `source`/`providerRef`, etc.; la memoria
  `episodic` sobrevive; dos reglas de guardrail del mismo tipo (o dos tools con el mismo
  nombre) ya no colisionan en el id del nodo.
- **Proveedores y estrategias según core:** el dropdown ofrece sólo lo que
  `build_candidate_provider` construye (`ollama`, `openai_compat`, `openai`, `azure_openai`,
  `litellm`, `centinela`, o auto/`providerRef`) y suma `capability_match`; un valor viejo
  (`vllm`, `onnx`…) se muestra marcado en vez de reescribirse.
- **La memoria que arma Forge es la que core construye:** conversacional `redis` con
  `connection.url` (default `redis://redis:6379/0`), en el wizard, el panel del canvas y el
  preset. Se quitan los presets de memoria semántica/episódica, que core ignora; si un agente
  ya las declara, se conservan intactas y se avisa.
- **Tipos de tool según core:** `builtin`, `agent`, `client`, `integration`, `api` y `mcp`
  (los que `engine.py` cablea). Editar una tool en el canvas ya no borra `connection`,
  `actions`, `rate_limit` ni el manifiesto de `api`/`mcp`; se puede fijar
  `max_result_tokens` por tool en el canvas y en el wizard. Forge no escribe claves que core
  ignora para el tipo (`description` sólo en `agent`/`client`/`api`, y vacía sólo si ya
  estaba; `connection` de memoria sólo con URL), y `api`/`mcp` sólo se ofrecen a una tool
  que ya es de ese tipo, porque sin su manifiesto core no arranca el agente.
- **El canvas muestra cada candidato de `model.default` como un nodo:** borrar uno saca
  exactamente ese candidato y los guardados siguientes no siguen borrando el siguiente.

### Changed (Astromesh Forge)

- **Forge al dia con las secciones que core 0.71 aplica.** El tipo del manifiesto trae
  `permissions.denied_actions` y `orchestration.max_handoffs` y deja de declarar
  `permissions.filesystem/network/execution` (core las ignora); el wizard ya no dice que
  core no usa la memoria semantica/episodica, sino que resume backend y `embeddings` (con
  aviso si faltan: el runtime no carga el agente), el patron `swarm` se describe como handoff a
  una tool `type: agent` y suma el campo `max_handoffs`. El test de ida y vuelta cubre
  permissions, semantica con embeddings, episodica, `max_handoffs` y `timeout_seconds`.
  (`astromesh-forge`)
- **Forge emite y edita las reglas de guardrails que core 0.70.0 aplica.** Sólo ofrece los
  cinco tipos soportados (`pii_detection`, `topic_filter`, `max_length`, `content_filter`,
  `cost_limit`), cada uno en la dirección que core acepta (`topic_filter` y `max_length` sólo
  en entrada, `content_filter` sólo en salida), con sus acciones y defaults (`redact`, `warn`,
  `truncate`, `redact`, `block`) y sus campos (temas, `max_chars`, patrones/keywords,
  `max_tokens_per_turn` + `count`, `message`), tanto en el wizard como en el panel del canvas.
  Los presets de seguridad sólo producen reglas válidas (`cost_limit` en 4000). Forge →
  0.26.0. (`astromesh-forge`)

## [0.70.0] - 2026-10-14

**Breaking for existing manifests.** Agentes fuera de este repo que ya declaran
`guardrails` cambian en silencio:

- `pii_detection` de entrada ahora redacta (default `redact`). El regex de teléfono
  coincide con cualquier número de 10 dígitos, así que IDs de pedido, tarjetas y teléfonos
  dejan de llegar a las tools. Recomendado: mover la redacción a la salida si las tools
  necesitan esos valores.
- `cost_limit.max_tokens_per_turn` es ahora un presupuesto de tokens de salida de toda la
  corrida. Los valores viejos de los templates (500-1500) cortan corridas con tools.
  Recomendado: alrededor de 4000.
- `max_length` trunca por default a 10000 caracteres.
- `blocked_categories` / `allowed_topics` se ignoran, con un warning al cargar.
- Un bloqueo devuelve una respuesta normal con `blocked: true` en lugar de un error (antes
  un bloqueo por tema salía como HTTP 404 desde la ruta de run).

### Added (Backend)

- `POST /v1/agents/{name}/run` y el `done` del WebSocket devuelven `blocked` y
  `guardrail`.

- **`cost_limit` es un presupuesto real de tokens de la corrida**: suma el `usage` del
  proveedor de cada llamada al modelo (`count: output`, default, o `total`) y, si antes
  de una nueva llamada ya se pasó `max_tokens_per_turn`, la corrida termina con el
  rechazo (`guardrail.direction: run`). Funciona aunque el patrón se trague el error
  (Glyph). **El stream respeta las reglas de salida**: cada evento `token` se filtra, y
  no se emite si una regla lo bloquea.

### Changed

- Manifiestos y templates de `config/` alineados con los guardrails que ahora se aplican:
  `cost_limit` a 4000 tokens de salida por corrida; fuera `allowed_topics` y
  `blocked_categories` (requieren un clasificador); `debt-collector`, `payment-reminder` y
  `returns-claims` dejan de redactar PII de entrada (sus IDs numéricos se confundían con
  teléfonos o tarjetas) y la redactan en la salida. El schema de VS Code documenta cada
  regla, acción y alias.
- **Guardrails reescritos** (`core/guardrails.py`): las reglas se normalizan y validan al
  cargar el agente (lo inválido se descarta con warning, nunca impide cargar); se aceptan
  los nombres de los docs como alias (`forbidden_topics`, `max_characters`,
  `forbidden_keywords`); bloquear levanta `GuardrailBlocked` en lugar de `ValueError`;
  `pii_detection` admite `block` y `warn`; `max_length` admite `block`; `content_filter`
  admite `block`; `cost_limit` deja de truncar el texto y pasa a ser un presupuesto de
  tokens de la corrida. `blocked_categories` y `allowed_topics` no se soportan (requieren
  un clasificador) y avisan al cargar.

### Fixed

- **`spec.guardrails` se aplica.** Hasta ahora se parseaba y nada lo leía: un agente con
  `pii_detection: redact` mandaba los emails al modelo. Las reglas de entrada corren antes
  de memoria, RAG y modelo (en una query multimodal, sobre cada parte de texto); las de
  salida, sobre la respuesta antes de persistirla y de armar `data`. Un bloqueo devuelve
  una respuesta de rechazo (`answer` = `message` de la regla, `blocked: true`,
  `guardrail: {direction, rule, reason}`), no un error; un bloqueo de entrada no persiste
  el turno, y uno con una confirmación pendiente la descarta. Toda corrida devuelve
  `blocked` y `guardrail`. Spans `guardrails.input`/`guardrails.output` sin contenido.
- **Los guardrails de salida ya no filtran el contenido por la respuesta REST.** Con reglas
  de salida, el atributo `response` del span `llm.complete`, los eventos `orch_step` y los
  campos `thought`/`observation`/`result` de `steps` salen filtrados (con
  `[blocked by guardrail]` si una regla bloquea); un bloqueo de salida devuelve `steps: []`.
  Los argumentos de las tools no se filtran. Un corte por `cost_limit` cierra el span
  `orchestration` con error.

## [0.69.0] - 2026-10-13

### Changed

- El lector de knowledge bundles OKF sale del core: `astromesh/knowledge/okf.py` re-exporta
  desde la librería open source [`astromesh-okf`](https://github.com/monaccode/astromesh-okf)
  (nueva dependencia base `astromesh-okf>=0.1,<0.2`, sólo trae `pyyaml`). `spec.knowledge.bundle`
  y las tools `kb_index`/`kb_read`/`kb_find` se comportan igual; sus descripciones son las de la
  librería. Los avisos del log pasan a inglés (`okf: skipped N invalid concept(s) in …`).

### Fixed

- Un concepto cuyo frontmatter usa anclas o alias de YAML (`&a`/`*a`, también `<<: *a`) se
  rechaza como inválido. Antes un alias que se referencia a sí mismo tiraba `RecursionError`
  en `kb_read`, `kb_find` y el índice raíz, y unos pocos alias anidados multiplicaban un
  archivo de 300 bytes hasta decenas de MB. Un bundle de terceros ya no puede tumbar al agente.
- Los errores de las tools `kb_*` ya no incluyen rutas absolutas del disco (`File name too
  long: '/ruta/…'`): un nombre imposible vuelve como `outside bundle: …` recortado, y un error
  de disco con su motivo sin la ruta.

### Added (Astromesh Forge)

- **Forge modela `spec.knowledge`** (pipeline, `top_k` y bundle de knowledge bundles OKF, core
  0.68.0) y lo edita desde el wizard (paso Tools). Un campo vacío quita la clave, así que nunca
  emite `knowledge: {}` ni `top_k` sin pipeline. Forge → 0.25.0. (`astromesh-forge`)

## [0.68.0] - 2026-10-11

### Added

- Knowledge bundles OKF: `spec.knowledge.bundle` apunta a un directorio
  [Open Knowledge Format](https://github.com/GoogleCloudPlatform/open-knowledge-format)
  v0.2 (también lee v0.1). El agente recibe `kb_index`, `kb_read` y `kb_find` para
  navegarlo y la variable de template `bundle_index` con el índice raíz, estable para el
  caché de prompts. Las señales de la spec llegan al modelo sin filtrar: nivel de
  confianza (`verified`), `stale_after`, y avisos para deprecated y draft; `kb_find`
  excluye los deprecated por defecto. Sólo lectura, confinado a la raíz del bundle
  (symlinks incluidos); nada del bundle se ejecuta. Ejemplo en
  `config/agents/okf-demo.agent.yaml`.

## [0.67.0] - 2026-10-07

### Added

- Evals de agentes: formato `kind: Eval` (`*.eval.yaml`, schema en
  `vscode-extension/schemas/eval.schema.json`) y el runner `astromesh-eval <config_dir>`.
  Casos de uno o más turnos con asserts (`contains`, `not_contains`, `regex`, `equals`,
  `tool_called`, `tool_not_called`) y una rúbrica opcional que califica un juez LLM. Las
  tools pueden llevar fixtures por caso (`tools_default: block` bloquea las demás) y la
  memoria conversacional corre aislada, sin tocar Redis. Reporta pass rate, tokens, caché,
  costo y latencia; sale con 1 bajo `thresholds` y con 2 por cualquier error de carga (YAML
  inválido o ilegible, agente inexistente, árbol de agentes que no arranca), sin correr
  ningún caso.

### Fixed

- `orchestration.stages` (pipeline, 0.65.0) en el `agent.schema.json`: el engine la leía pero el
  schema, con `additionalProperties: false`, rechazaba un pipeline válido.

## [0.66.0] - 2026-10-06

### Added (Backend)

- `astromesh/orchestration/observaciones.py`: `presentar` serializa el resultado de una tool
  como JSON y lo recorta a un presupuesto de tokens respetando su estructura (prefijo de una
  lista con aviso de omitidos, la lista más grande de un dict, o la cabeza del texto con
  marcador).
- `tools[].max_result_tokens` y `orchestration.max_tool_result_tokens`: el tope de tokens del
  resultado de una tool, por tool y por agente (default 8000). En una integración, api o mcp, el
  valor aplica a todas las tools que esa definición registra. Un valor inválido avisa al cargar y
  usa el default.
- Traza: `tool.result_tokens` en el span `tool.call`; los steps recortados llevan `truncated` y
  `omitted`.

### Changed

- **El resultado de una tool entra al modelo con tope y como JSON.** `ciclo_de_tools` (ReAct,
  plan_and_execute, pipeline, fan_out, supervisor) pasa cada observación por `presentar`: un
  dict/lista llega como JSON compacto en lugar del repr de Python, y lo que supera el presupuesto se
  recorta respetando la estructura (default 8000 tokens). Glyph no cambia: sus programas reciben los
  datos completos.

### Fixed

- `max_result_tokens` en una tool `type: mcp` ya no deja al agente en draft: la ficha del servidor
  MCP rechazaba la clave como extra.
- El aviso `confirmacion_requerida` llega entero al modelo, sin tope: tiene que repetir esos
  argumentos exactos para que la confirmación funcione.
- `presentar` recorta la lista más grande aunque esté anidada en dicts (`{"data": {"results":
  [...]}}`) y conserva las demás claves en cada nivel; antes un dict así caía al recorte de texto
  y llegaba como JSON inválido. La búsqueda del recorte sondea con `len/4` y sólo verifica con el
  tokenizer el candidato elegido; `tool.result_tokens` es la estimación `len/4`.

## [0.65.0] - 2026-10-06

### Changed (Backend)

- **`plan_and_execute`, `pipeline` y `parallel_fan_out` son conversacionales**: en
  `plan_and_execute` y `parallel_fan_out` el que planifica / descompone Y el que sintetiza
  reciben el historial y el contexto del turno (`consumes_turn_context`); en `pipeline`, sólo
  la primera etapa. Cada paso, etapa o subtarea corre el mismo ciclo de tools que `react`, sin
  el historial: el resultado de una tool vuelve al modelo (antes `fan_out`
  descartaba las tool_calls y `pipeline` pasaba la observación cruda a la etapa siguiente).
- **`pipeline` lee `orchestration.stages`** (2–6 nombres de 1–40 caracteres); sin la clave,
  `analyze/process/synthesize`.
- **`supervisor` reescrito sobre tools nativas**: sus trabajadores son las tools `type: agent`
  del manifiesto y son lo único que se le ofrece al modelo; sin ninguna, `AgentConfigError`.
- **Un `orchestration.pattern` desconocido es `AgentConfigError`** al construir el agente; antes
  caía en `react` sin avisar.
- Un `orchestration.pattern: null` explícito es `react`. Topes: 6 pasos de plan y 4 subtareas;
  `parallel_fan_out` cancela las demás subtareas cuando una falla.
- `swarm` no cambia.

## [0.64.0] - 2026-10-05

### Added (Backend)

- **`prompts.context`**: template opcional para lo que cambia en cada turno (RAG, prefetch).
  Se antepone al mensaje del usuario actual, así system, tools e historial quedan como
  prefijo estable y el caché automático del proveedor (Kimi/Moonshot) los sirve. El turno
  guardado en memoria sigue siendo la query original. Con patrones que no lo separan
  (`plan_and_execute`, etc.) va al final del system, con un warning al cargar.
- Warning al cargar cuando `prompts.system` usa `knowledge`, `prefetch` o
  `memory.semantic`/`episodic` dentro de bloques Jinja (`{{ }}`/`{% %}`), no en prosa: rompe
  el caché; moverlo a `prompts.context`.
- `cache.hit_ratio` en el span `llm.complete` (`cached_tokens / input_tokens`).
- Patrones `react` y `glyph`: anteponen el contexto del turno (`_turn_context`) al mensaje del
  usuario actual, al final de la conversación, para que lo anterior sea prefijo cacheable.
- `astromesh/core/tokens.py`: conteo de tokens (litellm si está instalado, si no `len/4`) y
  resolución de la ventana de contexto del modelo, sin dependencias nuevas en el core.
- `context_window` en el candidato del modelo: fija la ventana de contexto. Sin él se usa
  `num_ctx` (Ollama) o lo que sepa litellm; con varios candidatos gana la más chica. Si la
  ventana es desconocida (sin `context_window`, sin `num_ctx` y litellm no conoce el modelo)
  el historial **no** se recorta por presupuesto, sólo por `max_turns`, y el agente avisa al
  cargar: declará `context_window` para activar el presupuesto.

### Fixed

- **Memoria conversacional: los turnos se guardan con `token_count`** (antes siempre 0, así
  que `token_budget` metía el historial entero). Las filas viejas se estiman al leerlas.
  Una falla del resumen ya no rompe `persist_turn`.
- **`strategy: summary` resume de verdad**, con el rol `summarizer` del agente (o `default`).
  El resumen es incremental: una vez superado `max_turns`, tras cada respuesta del assistant
  (una vez por intercambio) integra al resumen anterior los turnos que acaban de salir de la
  ventana verbatim, sin solaparse con ella ni perder turnos. Corre inline: suma la latencia
  de una llamada al rol `summarizer` a esa corrida.
- **El historial llega al modelo como mensajes, con presupuesto real.** El presupuesto es la
  ventana del modelo menos el system prompt, las tools y la respuesta (antes 4096 fijos). Los
  agentes con `memory.conversational` cuyo system prompt no usa `memory.conversation`
  **empiezan a recordar** la conversación (antes no la recibían), y el system prompt queda
  igual entre turnos, así que el caché de prompts puede actuar. Los templates que meten
  `memory.conversation` en el system prompt siguen andando igual y emiten un warning al
  cargar.

### Changed

- Con conteos reales, `persist_turn` guarda en la memoria semántica las respuestas de más de
  50 tokens cuando el agente tiene semántica cableada (antes nunca ocurría).
- Sólo los patrones `react` y `glyph` consumen el historial como mensajes; los demás siguen
  como antes.
- `MemoryManager.build_context` sin `max_tokens` ya no recorta (lo usa el ADK); con
  `strategy: summary` devuelve hasta `max_turns` turnos más el resumen (antes 5).

### Removed

- `astromesh/memory/strategies/sliding_window.py` y `summary.py`: no los usaba nadie.

### Added (Astromesh Node)

- **Tarball para Mac Intel.** El release de macOS se arma dos veces, en `macos-latest` (Apple
  silicon) y en `macos-15-intel`, y cada tarball se instala y corre en un runner limpio de su
  arquitectura antes de publicar. El nombre lleva la arquitectura:
  `astromesh-node-<versión>-macos-arm64.tar.gz` y `...-macos-x86_64.tar.gz` (hasta 0.1.9 había
  uno solo, `-macos.tar.gz`, y era arm64).

### Added (Astromesh ADK)

- **Ejecución remota por nombre.** Con una conexión en efecto (`agent.bind()`, `remote()` o
  `connect()`, en ese orden), `run()` llama a `POST /v1/agents/{name}/run` del nodo y `stream()`
  a su WebSocket, con la API key como `Authorization: Bearer` y `X-API-Key`; devuelven el mismo
  `RunResult`/`StreamEvent` (con `propuestas` en `metadata`). El agente tiene que estar desplegado
  en el nodo con ese nombre: las `@tool` locales no viajan. 404 → `AgentNotFoundError`, error del
  nodo → `RemoteError`, nodo inalcanzable → `RemoteUnavailableError`. Hasta ahora la conexión se
  guardaba y se ignoraba: todo corría local (`astromesh_adk/_remote.py`).

### Fixed (Astromesh ADK)

- **`get_connection()` ve la conexión de `connect()` desde cualquier tarea.** `connect()` escribía
  un contextvar, invisible para las tareas asyncio ya creadas, y la global que la función decía
  consultar nunca se leía. Ahora el contextvar es sólo de `remote()`.

### Changed (Astromesh Orbit)

- **`orbit apply` pide confirmación antes de crear recursos pagos**, como `destroy` y
  `terraform apply`. Antes no preguntaba nunca y `--auto-approve` no tenía nada que saltear. Un
  script que corra `orbit apply` sin la terminal tiene que agregar `--auto-approve`.

### Fixed (Astromesh Orbit)

- **`orbit init --provider/--preset` responden las preguntas del wizard.** Se aceptaban y se
  ignoraban; ahora un preset o provider desconocido falla antes de empezar.


## [0.63.0] - 2026-09-30

### Added (Backend)

- **`conocimiento.vencimientos()`.** Acción de lectura de la integración `conocimiento`: las fechas
  de vencimiento de ARCA (IVA, autónomos, F.931, servicio doméstico, monotributo, Ganancias y Bienes
  Personales) para un CUIT. Hace `POST /api/conocimiento/vencimientos` contra el `base_url` de la
  conexión, con la API key en `X-Api-Key`, y el cuerpo lleva `cuit` y, sólo si se pasan, `desde` y
  `hasta` (YYYY-MM-DD). La respuesta del backend (`vencimientos`, `cubreHasta`, `aviso`) llega tal cual.

## [0.62.0] - 2026-09-29

### Added (Backend)

- **Integración `google_calendar`, de lectura.** `list_calendars()` lista los calendarios que ve la
  cuenta conectada (`calendarList.list`, que Google no acepta con el permiso `calendar.events`: pide
  `calendar.calendarlist.readonly` u otro más amplio), `list_events()` los eventos de un calendario
  (por defecto `primary`) en un rango de fechas, ordenados por inicio y con las series repetidas ya
  expandidas, y `get_event()` el detalle de uno.
- **`gmail.read_message()`.** El correo como texto: cabeceras, cuerpo en el juego de caracteres
  original (el texto plano, o el HTML sin etiquetas si no hay plano) y los NOMBRES de los adjuntos
  (no su tipo ni su tamaño; no se leen). Tope de 20.000 caracteres: un correo más largo llega
  recortado y con `recortado: true`. Si Gmail manda el cuerpo como adjunto (`attachmentId` sin
  `data`, típico de un cuerpo muy grande) `texto` lo avisa en vez de quedar vacío.
- **`google_drive.read_file()`.** Lee texto, JSON y XML tal cual; un Doc o una presentación de Google
  se exportan a texto plano (no Markdown) y una hoja de cálculo a CSV, sólo la primera hoja. Un
  binario (PDF, imagen, Office…) se rechaza con un error claro antes de pedir el contenido. Se lee
  en streaming y se corta a 200 KB de bytes y 50.000 caracteres; lo que pasa de eso llega recortado.
  Un 3xx del contenido es un fallo (el cliente no sigue redirects), no un archivo vacío. El id del
  archivo pasa por la misma guarda de ruta que el resto de las acciones.

Nada de esto escribe.

## [0.61.0] - 2026-09-28

### Added (Backend)

- **Un sub-agente propone sobre la lista de quien lo llamó.** La tool `type: agent` le pasa al
  hijo la lista de propuestas de la corrida padre (`propuestas_padre`, `core/tools.py`), y lo que
  el hijo propone con una tool `mode: propose` sale en `propuestas` de la respuesta del PADRE con
  `via: <metadata.name del hijo>`. Antes, una corrida re-entrante sólo podía rechazarlo
  (`SOLO_PRINCIPAL`). El tope de 20 es de la corrida entera, hijos incluidos; los 16 KB siguen
  siendo por propuesta. La respuesta del hijo no repite las propuestas. Un paso de workflow o de
  `spec.chain` no recibe lista y sigue rechazando como antes. Lo usan los especialistas de CLARUS
  OFFICIUM (`tests/test_propuestas.py`).
- **Conocido:** si un sub-agente falla DESPUÉS de proponer, lo que propuso queda en la lista del
  padre, y si el padre lo reintenta puede volver a proponerlo. Cada propuesta la aprueba una
  persona y CLARUS muestra el `via`.

### Fixed (Astromesh Node)

- **El tarball de macOS y el zip de Windows funcionan fuera de CI.** Tenían el mismo defecto que
  los paquetes de Linux hasta 0.1.7: el venv se armaba en `staging/` con el Python de
  `setup-python`, así que en macOS cada comando fallaba con `bad interpreter` (medido en una Mac
  arm64) y en Windows los launchers apuntaban a `D:\a\...\staging`. Ahora traen su propio
  CPython 3.12 (python-build-standalone stripped, sha256 fijado) y el venv se arma en su ruta
  final (`/usr/local/opt/astromesh`, `C:\Program Files\Astromesh`). `install.sh`/`install.ps1`
  reemplazan la copia anterior en vez de anidarla. El release instala y corre cada archivo en un
  runner limpio (`verify-macos`, `verify-windows`) antes de publicar.

### Fixed (Astromesh Node)

- **Los paquetes `.deb` y `.rpm` funcionan fuera de CI.** Hasta 0.1.7 el venv se armaba en un
  directorio de staging con el Python del toolcache del runner de GitHub: cada paquete publicado
  tenía shebangs a `/home/runner/...` e intérprete en `/opt/hostedtoolcache/...`, y fallaba con
  `bad interpreter` en cualquier máquina real (medido en Ubuntu 24.04 y Rocky 9). El `.rpm` además
  pedía `python3-venv`, que no existe en RHEL. Ahora el paquete trae su propio CPython 3.12
  (python-build-standalone, stripped, sha256 fijado) en `/opt/astromesh/python` y el venv se
  arma en su ruta final (`packaging/build-venv.sh`, compartido por deb y rpm); no depende del
  Python del sistema. `release-node.yml` instala el `.deb` en ubuntu:24.04 y debian:trixie y el
  `.rpm` en rockylinux:9 y los corre antes de publicar. Los scripts del paquete ya no fallan
  donde no hay `systemctl` (contenedores, chroots).
- **Actualizar el paquete ya no deja el servicio parado ni deshabilitado.** `preremove.sh` hacía
  stop + disable siempre, también en un upgrade: en rpm el `%preun` del paquete viejo corre
  después del `%post` del nuevo y dejaba el nodo parado y deshabilitado; en deb `prerm upgrade`
  lo paraba y nadie lo volvía a arrancar. Ahora sólo lo hace en una desinstalación real, y
  `postinstall.sh` distingue instalación nueva (`enable`, sin arrancar) de upgrade
  (`try-restart`, respetando si el admin lo había deshabilitado).
- **`astromeshctl init` encuentra sus perfiles en una instalación empaquetada.** Los buscaba
  relativos a su propio archivo, lo que sólo existía en un checkout: instalado apuntaba adentro
  del venv, escribía un `runtime.yaml` vacío y seguía. Ahora los lee del config que el core ya
  empaqueta (`astromesh/_bundled/config`, o `config/` en editable) y, si falta el perfil, corta
  con código 1. Como admin usa el config dir de cada plataforma (en macOS y Windows no es
  `/etc/astromesh`). La copia duplicada `astromesh-node/config/profiles` se va; el `.deb`/`.rpm`
  toma los perfiles de `config/profiles`.

### Fixed (Astromesh Node)

- **`--foreground` ya no muere con SIGHUP.** `ForegroundManager` guardaba el handler de recarga
  pero no registraba la señal, y la acción por defecto de SIGHUP es terminar el proceso: en
  Docker o en dev, `kill -HUP` mataba el daemon en vez de recargar los agentes
  (`astromesh-node/src/astromesh_node/platform/foreground.py`).

### Fixed (Astromesh Orbit)

- **El wizard de `orbit init` proponía `dev`, que el schema rechaza.** Su default no validaba:
  `orbit plan` fallaba sobre el archivo que el propio wizard escribía. Ahora las opciones y el
  default salen de `OrbitMetadata.environment` (`astromesh_orbit/wizard/interactive.py`).

### Fixed (Astromesh Node)

- **`validate` y `config validate` salen con `1` cuando encuentran errores.** Imprimían los
  errores y salían con `0`, así que no servían de gate en CI; `config validate` salía con `0`
  incluso sin directorio de config (`astromesh-node/src/astromesh_node/cli/commands/`).

## [0.60.0] - 2026-09-28

### Added (Backend)

- **`AgentRuntime.reload()`: recargar agentes y RAG del disco sin reiniciar.** Relee
  `config/rag/` y `config/agents/`, construye todo aparte y reemplaza el estado de una vez: un
  ciclo entre agentes o una cadena que no compila levanta y deja el runtime como estaba; un
  agente que no construye queda en `draft` con su error sin arrastrar a los demás; un agente
  pausado sigue pausado. Devuelve `{added, updated, removed, failed}`. Con
  `ASTROMESH_PERSIST_AGENTS=0` se rechaza: el disco no es la fuente y releerlo borraría los
  agentes registrados por API (`astromesh/runtime/engine.py`).

### Fixed (Backend)

- **Un sub-agente sin `agent:` tiraba abajo el arranque entero.** `_detect_circular_refs`
  leía `t["agent"]` y el `KeyError` salía de `bootstrap()` antes del try por agente. Ahora ese
  agente queda en `draft` con su error y los demás arrancan. Era la forma que generaba el
  editor visual de Cortex hasta 0.20.0.

### Added (Docs site)

- **`configuration/tenant-apis-and-mcp`**: tools `api` y `mcp` del tenant, la guarda de host
  público, las colisiones de nombre y `mode: propose` con la forma de `propuestas`.
- **`spec.prefetch`** en `agent-yaml`, `praxis_lca` en el catálogo de integraciones, y qué recibe
  un handler (`caller_context`, sin las credenciales de la corrida).

### Changed (Docs site)

- La doc se alineó con el código de v0.59.0: el ejemplo de respuesta de `/run` y los eventos del
  WebSocket (`usage.by_model[].tokens_cached`, `propuestas`), la seguridad de los builtins de red y
  de `json_transform`, `cached_tokens` en el span `llm.complete`, las env vars que el runtime lee
  de verdad, los extras de instalación, y la sección MCP de `tool-registry` (describía un
  `transport` stdio/sse que el loader no tiene).
- Las páginas de CLI, Node, Orbit, ADK y Glyph dejan de documentar comandos y flags que no existen.

### Added (Astromesh Node)

- **`systemctl reload astromeshd` (SIGHUP) recarga los agentes de verdad.** Antes sólo
  escribía una línea en el log. Ahora avisa `RELOADING=1` (con `MONOTONIC_USEC`), corre
  `runtime.reload()`, actualiza los agentes en el mesh y avisa `READY=1`; una recarga rota se
  loguea y el daemon sigue. Los cambios en `runtime.yaml` requieren reinicio y se avisan.

### Fixed (Astromesh Node)

- **astromeshd ya no muere cada 30 segundos bajo systemd.** La unidad declara
  `WatchdogSec=30` y el daemon mandaba `READY=1` pero nunca `WATCHDOG=1`, así que systemd
  lo mataba y `Restart=on-failure` lo levantaba de nuevo, en loop. astromesh-os lo esquivaba
  con un drop-in `WatchdogSec=0`. Ahora `SystemdManager` hace ping a la mitad de
  `WATCHDOG_USEC` desde el event loop (si el loop se cuelga, el ping para y systemd lo
  reinicia, que es para lo que está el watchdog), respeta `WATCHDOG_PID` y deja de hacer
  ping en `notify_stopping` (`astromesh-node/src/astromesh_node/platform/systemd.py`).

### Fixed (Astromesh Forge)

- **Forge generaba tools que el runtime descarta.** Emitía `type: internal`, `rag`, `webhook` y un
  `mcp` con `server_url`, y el loader sólo acepta `builtin`, `agent`, `client`, `integration`,
  `api` y `mcp` (con otra forma); el agente cargaba sin esas tools y sin avisar. Ahora emite
  `builtin`, y un sub-agente lleva su `agent:` (antes faltaba y el build del agente fallaba con
  `KeyError`). Se sacan los presets de «Connections», que no podían cargar. Forge → 0.24.1.

### Changed (Release coordination)

- **astromesh-adk 0.3.1**, **astromesh-cli 0.3.1**: suben el piso de `astromesh` a `>=0.59.0`.
- **astromesh-node 0.1.3**: `astromesh>=0.59.0` y `astromesh-cli>=0.3.1`.
- **astromesh-orbit 0.4.2**, **astromesh-glyph 0.1.3**: liberación alineada, sin cambios.

## [0.59.1] - 2026-09-27

### Security

- **Los templates de Jinja que vienen de un manifiesto corren en sandbox**
  (`ImmutableSandboxedEnvironment`): el system prompt y el `when` de `spec.prefetch`
  (`astromesh/core/prompt_engine.py`), el `when` y los argumentos de un workflow
  (`astromesh/workflow/executor.py`) y el `context_transform` de una tool
  (`astromesh/core/tools.py`). El system prompt lleva texto que escribe un tenant (la persona de
  un empleado de CLARUS OFFICIUM, una plantilla de Centuria), y con un `Environment` sin sandbox
  un `{{ ''.__class__.__mro__ … }}` se evaluaba en el runtime compartido. Un prompt que intenta
  eso hace fallar la corrida ANTES de llamar al modelo (`tests/test_prompt_engine_sandbox.py`,
  `test_la_corrida_falla_con_un_prompt_ssti`). Verificado antes del release: los 35 agentes
  publicados en nexus-dev y nexus-mvp renderizan su prompt igual bajo el sandbox.

## [0.59.0] - 2026-09-25

### Added

- **`mode: propose`: una escritura de una API o de un servidor MCP del tenant que no se ejecuta**
  (`astromesh/integrations/propuestas.py`). Una operación `api` o una tool `mcp` con
  `writes: true` sólo carga con `mode: propose`; `writes: true` sin él sigue sin cargar el
  agente. Se registra con el mismo nombre y schema que una de lectura, y su handler no llama a
  nadie: valida los argumentos contra el schema (el subconjunto de `chain/validate.py`), los
  anota en la lista de la corrida y le contesta al modelo que quedó para aprobación. Topes: 20
  por corrida, argumentos ≤ 16 KB. `AgentRunResponse` y el `done` del WebSocket suman
  `propuestas` (vacía si no hubo). Una corrida re-entrante —sub-agente, paso de workflow o
  `spec.chain`, el servidor MCP de astromesh— no propone: se le rechaza al modelo en vez de
  perderse. Tampoco las rutas de canal que no devuelven `propuestas` (`api/routes/whatsapp.py`,
  `api/routes/agent_channels.py`, que corren con `admite_propuestas=False`): ahí el modelo recibe
  «este canal no admite escrituras con aprobación». Un error al validar los argumentos vuelve al
  modelo como error de la tool y nunca tumba la corrida (se perderían las ya anotadas).
  Un `mode` en una operación `api` de lectura ahora también rechaza el agente al construirlo —en
  `mcp` ya rechazaba antes, por el `extra="forbid"` de su modelo pydantic, pero `api.py` en
  0.58.0 ni siquiera leía `mode`: lo ignoraba sin más. Es un cambio de compatibilidad chico, que
  hoy nadie emite (ninguna ficha declara `mode` en una operación de lectura).
- **Toda tool `api` choca como una `mcp`**: si su nombre final coincide con cualquier otra tool del
  agente, antes o después en la lista, el agente no carga. Pisar una que propone la cambiaba por
  una llamada de verdad.

### Fixed

- **`chain/validate.py` acepta `type` como lista** (`["string", "null"]`, lo que emite zod
  `.nullable()`): vale si calza con cualquiera. Antes levantaba `TypeError: unhashable type`. Un
  `type` escalar se valida igual que antes.
- **`pydantic` acotado a `<3`** (`pyproject.toml`): la imagen Docker instala sin el lockfile
  (`uv pip install .`), así que un mayor no fijado se resuelve solo al buildear — ya pasó una vez
  con `mcp` 2.2.0. Relockeado sin subir ninguna versión resuelta (`pydantic` sigue en 2.13.4 en
  los tres lockfiles).

## [0.58.0] - 2026-09-25

### Added

- **Tool `mcp`: el servidor MCP de un tenant, con su instantánea de tools inline en el
  manifiesto** (`astromesh/integrations/mcp.py`). `_build_agent` registra cada tool como
  `<slug con _>_<nombre en [a-z0-9_]>` con el `input_schema` de la instantánea, SIN abrir una
  conexión (la credencial llega por corrida, en la conexión, clave `credential`). Sólo lectura:
  una tool sin `writes: false` no carga el agente, igual que una ficha inválida, dos tools que
  normalizan al mismo nombre, un nombre de más de 64 o un runtime sin el extra `mcp`. Cada
  llamada es `llamar_tool_mcp` contra `base_url` de la conexión + `path`.
  Tampoco carga si el nombre final choca con otra tool del agente (builtin, `api`, integración
  u otro `mcp`), sin importar el orden de declaración: un repaso final atrapa el choque aunque la
  otra tool se declare DESPUÉS, que si no la pisaría sin avisar (`register_internal`). Tampoco si
  un `input_schema` no es `type: object`,
  pasa los 16 KB serializado o los 8 niveles, o si `auth.header` es un header reservado
  (`Host`, `Content-Type`, `Accept`, `Mcp-Session-Id`, …). Son los topes de CLARUS; el
  runtime no se los cree.

- **`TransportePineado`: la guarda de red de las tools `api` como transporte de httpx**
  (`astromesh/tools/builtin/_red.py`), para un cliente que arma sus propios requests. Resuelve
  cada host una vez por transporte y exige que todas sus IPs sean globales, conecta a la IP
  chequeada con el `Host` y el SNI originales, falla cerrado si el nombre no resuelve, pide
  `Accept-Encoding: identity` y rechaza otro `content-encoding` (el tope de 5 MB cuenta bytes
  decodificados: una bomba gzip no pasa), sirve a un solo host y anota en `motivo` la primera falla
  de la guarda (bloqueo, DNS, redirect, encoding, tope o timeout; un 4xx/5xx común no).

- **`llamar_tool_mcp`: una tool de un servidor MCP en una sesión corta** (`initialize` +
  `tools/call` + cierre) con el SDK oficial y `TransportePineado` (`astromesh/integrations/mcp.py`).
  Usa `streamable_http_client` con el cliente armado (`streamablehttp_client` está deprecado en el
  SDK 1.28.1), no sigue redirects y manda el `CallToolRequest` sin el `tools/list` extra que haría
  `ClientSession.call_tool`. El timeout (30 s) es de la llamada entera, no de cada request. Nunca
  levanta: `isError`, un error JSON-RPC, un host bloqueado, un 3xx, un 4xx/5xx («el servidor MCP
  contestó 401», sin la IP pineada), el timeout o un cuerpo de más de 5 MB vuelven como error de la
  tool, con el motivo que anotó el transporte cuando el SDK se traga la falla.

### Changed

- El extra `mcp` pide `mcp>=1.28.1,<2` (antes `>=1.0.0`): la llamada usa `streamable_http_client`
  con `http_client`, y mcp 2.x renombra `McpError` y pide otro cliente http. El `Dockerfile` raíz
  instala el extra sin lock (`uv pip install ".[…,mcp,…]"`), así que el techo es lo que le impide
  traer 2.x; los pods de 0.57.0 tienen mcp 2.2.0. Si igual llega un SDK incompatible, la llamada
  vuelve como error de la tool y no levanta.

### Fixed

- **NAT64 (`64:ff9b::/96`) se juzga por la IPv4 de adentro** en `_red` (`_ip_no_global`):
  `is_global` daba por global todo el prefijo, y en un cluster con NAT64 `64:ff9b::a00:5` llega a
  `10.0.0.5`. Ahora esa se bloquea y `64:ff9b::808:808` (8.8.8.8, lo que DNS64 le da a un host
  público sólo-IPv4) sale. Cierra el mismo agujero en las tools `api` de 0.57.0 y en
  `cliente_seguro()`.

## [0.57.0] - 2026-09-24

### Added

- **Tool `api`: la ficha de una API del tenant, inline en el manifiesto.** Cada operación se registra
  como `<slug con _>_<operación>` y reusa el ejecutor de integraciones entero (path, query, body,
  auth `header`/`bearer`/`basic`/`query`); la credencial viene de la conexión, en la clave
  `credential`. Sólo lectura: una operación sin `writes: false` o que no es GET/POST no carga el
  agente, igual que una ficha inválida — a diferencia de `integration`, acá levanta. Corre con
  `permitir_internos=False`; una respuesta que no es texto (sin `content-type`, la que no es UTF-8)
  o que pasa 5 MB —JSON incluido, no se recorta— vuelve como error de la tool. El `path` tiene que
  empezar con `/` y la ficha no puede declarar `request.headers` (`astromesh/integrations/api.py`).

### Security

- **El ejecutor de integraciones puede exigir host público.** `register_integration_tool` acepta
  `permitir_internos` (por defecto `True`, el catálogo no cambia): con `False` el request sale por
  `cliente_seguro` (`astromesh/tools/builtin/_red.py`) y un destino interno —IP privada, `*.svc`,
  `localhost`, o un nombre que resuelve a una IP no global— vuelve como error de la tool.
- **Ese camino (`permitir_internos=False`) pinea la conexión, sin ventana de DNS rebinding.**
  `pin_a_ip_publica()` (`astromesh/tools/builtin/_red.py`, vía `httpx.URL`) resuelve el nombre UNA
  sola vez, exige que TODAS las direcciones devueltas sean públicas y fija la conexión a esa IP en
  vez de dejar que httpx vuelva a resolver al conectar — un nombre con TTL bajo, que el tenant
  controla en su propio `base_url`, podía responder distinto entre el chequeo y la conexión real.
  Si la resolución FALLA, también bloquea (en vez de seguir sin pin, por hostname): degradar ahí
  reabriría la misma ventana. `Host` y SNI quedan con el nombre original —`.raw_host` ya lo trae
  IDNA-encodeado, y `.copy_with(host=ip)` conserva puerto, path y query byte a byte, con el
  corchete de una IPv6 puesto solo— así que la verificación del certificado TLS sigue siendo
  contra el nombre real, y un `Host` que ya venga en los headers del manifest se descarta antes de
  fijar el propio para que no salgan dos.

## [0.56.2] - 2026-09-23

### Security

- **`json_transform` renderiza en un sandbox.** El template lo escribe el modelo y se renderizaba
  con un `jinja2.Environment` común: `{{ lipsum.__globals__.os.popen(...) }}` ejecutaba código en el
  runtime, que es compartido y tiene las claves de los proveedores. Un documento que el agente lee
  alcanzaba para pedirlo. Ahora es `ImmutableSandboxedEnvironment` y un acceso prohibido devuelve
  el error de la tool (`astromesh/tools/builtin/utilities.py`).
- **Las tools de red no alcanzan destinos internos.** `http_request` bloqueaba sólo `localhost`, y
  `graphql_query`, `web_scrape` (que además sigue redirects) y `send_webhook` no bloqueaban nada: el
  modelo podía pedirle a Nexus, a Redis, a la base o a la metadata de la nube. Un chequeo común
  (`astromesh/tools/builtin/_red.py`) acepta sólo `http`/`https` hacia hosts públicos: rechaza
  nombres internos (sin punto, `*.svc`, `*.cluster.local`, `*.local`, `*.internal`) y nombres que
  resuelven a IPs no globales, y corre en cada salto de un redirect. `allow_localhost` de
  `http_request` sigue siendo la única salida, y es config del operador.
- **`wikipedia` no cambia de host.** El idioma armaba el host de la URL y lo decidía el modelo;
  ahora tiene que ser un código de idioma, y el tema viaja codificado.

## [0.56.1] - 2026-09-16

### Fixed

- **`praxis_presto.crear_presupuesto` pide el sku del resumen, no el id de la búsqueda.**
  La memoria del agente guarda el texto de la conversación y no los ids que devolvió
  `buscar_records`, así que pedir "el id de rows[].id" lo mandaba a re-buscar cada
  producto en el turno del «sí»: un viaje al LLM de más. Medido en replay contra
  PRESTO: con la descripción vieja 3 de 6 corridas re-buscaban; con ésta, 0 de 6, y
  el turno baja a 2 llamadas. Del otro lado, `prs_crear_presupuesto` acepta sku o id.

## [0.56.0] - 2026-09-16

### Added

- **`praxis_presto`: la integración del vertical PRESTO, con `crear_presupuesto`.**
  El vendedor armaba un presupuesto con tres escrituras genéricas de `praxis`
  —el presupuesto, una línea por producto, el paso a `confirmado`— y cada una
  costaba un viaje al LLM: medido en mvp, el turno tardaba 50 s. La acción
  llama a `prs_crear_presupuesto` de PRAXIS, que hace todo en una transacción y
  valida los productos antes de escribir. Las líneas viajan como lista de
  objetos (`{lineas}` solo en el string conserva el tipo) y el modelo ve su
  esquema por `items`.

## [0.55.0] - 2026-09-16

### Fixed

- **La observación de una agent tool es la respuesta, no la corrida entera.**
  Cuando un agente llamaba a otro como tool, volvía el resultado completo del
  hijo —`steps` y `trace` adentro, o sea el prompt y la respuesta de **cada**
  llamada que hizo—, y `ReActPattern` lo `str()`-ificaba entero dentro de la
  historia del padre. Medido contra nexus-dev con el técnico de PRESTO, eso
  sumaba ~13.000 tokens de entrada a cada vuelta siguiente del loop del que
  preguntó, y los paga el cliente. Ahora vuelve `answer`, más `data` /
  `data_error` cuando el hijo declara `output_schema`, y `error` si lo hay.
  No se pierde nada observable: `Agent.run` emite la traza del hijo al
  collector por su cuenta, y el span `tool.call` del padre ya guardaba un
  `str()` del resultado truncado a 5.000 caracteres
  (`core/tools.py`, `runtime/engine.py`).

## [0.54.0] - 2026-09-14

### Added

- **`usage.by_model[].tokens_cached`: los tokens de entrada que el proveedor
  sirvió de su caché, por modelo.** El runtime ya los leía
  (`providers/base.py`, `read_cached_tokens`) y los escribía en el span
  `llm.complete` desde 0.48.0, pero `usage_from_trace` no los sumaba al
  desglose y `ModelUsage` no tenía el campo: ni `/run` ni el evento `done` del
  WebSocket los devolvían. Ahora cada entrada lleva `tokens_cached`, 0 si el
  span no trae el atributo y acotado a los `tokens_in` del span. Nexus lo usa
  para cobrar esos tokens a la tarifa de caché.

## [0.53.0] - 2026-09-14

### Added

- **`conocimiento`: la base de conocimiento del tenant, como integración.**
  Una acción, `buscar_en_documentos` (`POST /api/conocimiento/buscar`, cuerpo
  `{consulta, max?}`), sin `writes`: busca por significado en los documentos
  que el cliente subió y devuelve `{disponible, fragmentos}`. `base_url` y la
  clave (`X-Api-Key`) vienen de la conexión. La descripción le dice al modelo
  que los números del catálogo no salen de acá. La usa el técnico de PRESTO.

## [0.52.2] - 2026-09-14

### Fixed

- **`praxis_lca`: el «no» a la oferta de membresía se registra.**
  `responder_oferta_membresia` creaba el `lca_pendiente` `oferta_rechazada` ya
  en `resuelto`, y PRAXIS rechaza crear un registro fuera del estado inicial
  (`abierto`): todo «no» fallaba y la regla de no volver a ofrecer por treinta
  días nunca se activaba. Ahora nace `abierto` y se cierra con un `PATCH`; si
  el cierre falla, se informa en vez de tragarse.

## [0.52.1] - 2026-09-14

### Fixed

- **Una integración del catálogo recibe el contexto de quien escribe.** Desde
  0.47.0, `ToolRegistry.execute` armaba `caller_context` filtrando el dict que
  el engine le pasa a la tool (`agent`, `session`, `connections`, `secrets`),
  y ese dict nunca llevó el contexto del llamador: `sender`, `sender_phone` y
  compañía no llegaban a ningún handler en una corrida real. `praxis_lca` no
  identificaba a ningún productor (medido en dev el 2026-09-14) y
  `praxis_alcaldia` sólo andaba por su respaldo del `session_id`. Ahora el
  engine manda el contexto público del llamador bajo `caller_context`, en el
  `tool_fn` y en el prefetch.

### Security

- **Un handler de integración deja de recibir las credenciales de la corrida.**
  El mismo `caller_context` le entregaba `connections` y `secrets` a cada
  handler. Ahora recibe sólo el contexto del llamador, sin claves `_`.

## [0.52.0] - 2026-09-12

### Added

- **`praxis_lca` en el catálogo de integraciones**: las trece acciones con las
  que el agente de la vertical LCA Empleado habla con el ERP PRAXIS por
  WhatsApp/Telegram. Ficha del productor, alta y corrección de productos, stock
  con proyección, resumen semanal, envíos abiertos, liquidaciones,
  confirmar/rechazar un envío, pedir reposición, escalar a una persona y la
  oferta de membresía.

  **La integración existe por el aislamiento, no por comodidad.** PRAXIS tiene
  RLS por tenant pero **no por fila**, así que una consulta a `lca_envio` trae
  el tenant entero: la única barrera que impide que un productor vea o toque lo
  de otro vive en estos handlers. Las trece acciones resuelven la identidad
  desde `caller_context['sender_phone']` —nunca desde un argumento que el
  modelo pueda inventar—, ninguna expone un parámetro por donde nombrar a otro
  productor, y las cuatro que reciben un id verifican pertenencia **antes** de
  invocar la función de PRAXIS.

  Dos cosas que el camino dejó fijadas con tests, porque las dos fallan en
  silencio: (1) los filtros van por `params=` y nunca concatenados a la URL —un
  `+` literal en un teléfono lo decodifica el servidor como **espacio**, y
  entonces no se identifica **ningún** productor; (2) `mis_envios_abiertos`
  filtra por producto propio **en la query** y no en Python, porque con ~300
  productores el conjunto abierto del tenant pasa el tope de filas y un envío
  propio se caía de la página, que el productor lee como "no tenés nada
  pendiente".

## [0.51.1] - 2026-09-12

### Fixed

- **Un `when` de `spec.prefetch` con un error de sintaxis mataba TODOS los
  turnos del agente, no sólo el prefetch.** `validar_prefetch` sólo chequeaba
  que `when` fuera un `str`; nunca lo compilaba. `ejecutar_prefetch` evaluaba
  esa expresión con `prompt_engine.evaluate` **fuera** del `try` que envuelve
  la llamada a la tool, así que un `TemplateSyntaxError` (`prefetch.persona
  and`, por ejemplo) se escapaba de `ejecutar_prefetch`, de `Agent.run`, y
  tumbaba cada mensaje que le llegara al agente — exactamente lo que este
  bloque existe para evitar, ya que una declaración inválida en cualquier otro
  campo (`tool`, `arguments`) sí quedaba atajada al cargar.

  Ahora `validar_prefetch` **compila** cada `when` (`Environment.compile_expression`,
  sin evaluar) y cada valor de `arguments` (`Environment.from_string`) al
  cargar el agente, así que un template roto en cualquiera de los dos campos
  no carga el agente — igual que el resto de los chequeos de este bloque —
  en vez de esperar al primer mensaje real para reventar. Referirse a una
  variable que sólo existe en runtime (`prefetch.x`, del propio bloque) sigue
  siendo válido: compilar no lee variables, sólo parsea.

  Un `when` que compila pero **falla al evaluarse en runtime** (depende de
  datos — p.ej. una expresión que divide por cero) ya no puede pasar: ahora
  se evalúa DENTRO del mismo `try` que la llamada a la tool y degrada igual
  que una búsqueda fallida, dejando `{success: false, ...}` para esa entrada
  y dejando que el resto del turno complete. Un `when` falso (sin error) sigue
  sin abrir el span `tool.prefetch` — eso no cambió.

## [0.51.0] - 2026-09-11

### Added

- **`spec.prefetch`: búsquedas de solo lectura antes del LLM.** Una lista de
  entradas `{name, tool, arguments, when}` que el runtime corre en orden, entre
  `rag_build` y `prompt_render`, por `ToolRegistry.execute` y con las mismas
  credenciales de la corrida que usa `tool_fn`. El resultado queda en la variable
  `prefetch` del prompt (`prefetch.<name>` = `{success, data, metadata, error}`) y
  cada llamada deja un span `tool.prefetch`.

  Por qué existe: un turno que siempre empieza buscando lo mismo gasta un viaje
  al LLM por búsqueda sólo para decidir hacerla. Medido en el auditor del kiosco
  de CLARUS: ~5 s por viaje contra ~55 ms de la búsqueda.

  Tres cosas que no se deducen del diff:

  - **`when` es una expresión, no un string renderizado.** `{{ rows }}` de una
    lista vacía renderiza `"[]"`, que no es vacío. Se evalúa con
    `PromptEngine.evaluate` (`compile_expression`).
  - **Una declaración inválida no carga el agente** (tool no registrada, acción
    que no es GET, acción en `confirm`, `name` repetido), a diferencia del resto
    del spec: saltearlo en silencio deja al modelo sin los datos.
  - **Una búsqueda que falla no tumba la corrida**: queda `success: false` y el
    modelo conserva sus tools. Un prompt que lea `prefetch` en un runtime anterior
    tiene que guardarse con `prefetch is defined`: `SilentUndefined` no silencia
    leer un atributo de algo indefinido.

## [0.50.0] - 2026-09-08

### Added

- **Precio para los tres modelos Kimi que faltaban.** `PRICING` sólo conocía
  `kimi-k2.5` y `kimi-k2.6`, y `estimated_cost()` devuelve **0.0** para un modelo
  que no encuentra: apuntar un agente a `kimi-k3` lo dejaba corriendo bien y
  costando cero en todo ledger río abajo, con los topes de gasto sin nada que
  medir. Entran `kimi-k2.7-code`, `kimi-k2.7-code-highspeed` y `kimi-k3`, con su
  tarifa de contexto cacheado en `CACHE_INPUT_PRICING`.

  Los números salen de las tablas **publicadas por el vendedor**, leídas el
  2026-09-08 (`platform.kimi.ai/docs/pricing/chat-{k26,k27-code,k3}`), y la
  tabla ahora dice de dónde: el comentario decía *"confirm against the account
  before publishing"* y nadie podía saber si eso se había hecho. Lo que las hace
  creíbles es que **`kimi-k2.6` ya coincidía con sus tres números** —0.95 /
  0.16 / 4.00 por 1M— antes de que esta tabla citara una fuente.

  **El saldo de la cuenta NO sirve para confirmarlas**: `/v1/users/me/balance`
  liquida en diferido (medido el 2026-09-08: dos llamadas pagas, saldo idéntico
  12s después), así que una lectura antes/después da cero y no prueba nada.

  `kimi-k2.5` queda con su fila aunque Moonshot lo haya dado de baja (404 desde
  el 2026-09-08): sacarle el precio reescribiría lo que costó una corrida
  pasada, y ya no hay forma de llamarlo.

  Dos tests lo sostienen. Uno declara la tabla del vendedor **en las unidades del
  vendedor** (USD por 1M) y compara contra el per-1k del código, porque el error
  probable no es copiar mal un número sino perder un cero al dividir —y eso cobra
  10x sin que nada falle—; escrito en per-1k a los dos lados, el test compararía
  el mismo desliz contra sí mismo. El otro exige que todo Kimi con precio tenga
  tarifa cacheada: sin ella `estimated_cost` cae a la de cache-miss y el
  descuento, que en k3 es 10x, desaparece en silencio.

## [0.49.0] - 2026-09-08

### Added

- **`praxis.obtener_record`: un agente ya puede seguir una relación.** La
  integración de PRAXIS tenía tres acciones y ninguna leía un registro por su
  id: `buscar_records` es `GET /api/data/{entidad}` con `filter`, y ese filtro
  resuelve contra los campos **declarados** de la entidad
  (`praxis/apps/backend/src/records/query-builder.ts:224`) — `id` es columna de
  sistema, no campo, así que `id:eq:<uuid>` sale **422 `unknown field 'id'`**.
  O sea que el agente podía escribir por id (`actualizar_record` es
  `PATCH /api/data/{entidad}/{id}`) pero no leer por id, aunque PRAXIS sirve
  esa ruta desde siempre (`records.controller.ts:192`).

  **Lo que costó el hueco, medido en `praxis-mvp` el 2026-09-08:** el agente de
  FAINANSU leyó un `fai_contacto`, sacó su campo `empresa` —un uuid—, intentó
  `fai_empresa id:eq:<uuid>`, se comió el 422, cayó a buscar por nombre y
  terminó con **dos `FAinansu` creadas con 2,7 segundos de diferencia**. No
  falló nada visible: duplicó.

  La descripción de la acción nombra el 422 y el 404 a propósito. El modelo
  sólo lee eso, y las dos cosas que tiene que saber son que el atajo por
  `filter` no existe y que un 404 **no es permiso para crear de nuevo** —que
  fue exactamente el camino al duplicado—. Hay un test que se pone rojo si
  alguien recorta cualquiera de las dos.

### Fixed

- **La CI estaba roja en `main` desde el 2026-09-04, por tres cosas y ninguna
  era un test.** El job `test` moría en `ruff format --check` sobre dos
  archivos que la 0.48.0 no formateó (`astromesh/core/tools.py` y
  `tests/test_integration_catalog_praxis_alcaldia.py`), y como el formato corre
  **antes** que `pytest`, la suite no llegaba a ejecutarse nunca. `test-cli` y
  `test-node` morían a los 4 segundos en `uv sync --locked`: los locks de esos
  dos subproyectos habían quedado en `astromesh 0.45.0`. Las tres arregladas;
  los tres jobs corren de verdad otra vez.

## [0.48.0] - 2026-09-04

### Changed

- **ReAct agrupa las tool calls de una misma respuesta en UN mensaje del
  asistente.** El bucle emitía un `assistant` POR cada `tool_call`, y cada uno
  repetía el mismo `content` y el mismo `reasoning_content` de esa respuesta —
  que en un modelo de razonamiento (Kimi k2.x) es la parte más larga del
  mensaje. Con tres tools en una respuesta el razonamiento viajaba tres veces,
  y como el transcripto se re-manda entero en cada vuelta siguiente del bucle,
  ese triple se volvía a pagar en todas. Ahora va un `assistant` con la lista
  completa de `tool_calls` seguido de un `tool` por cada uno, apareados por
  `tool_call_id`, que además es la forma que el protocolo de OpenAI define.
  El caso de UNA sola tool no cambia de forma, y hay un test que lo fija:
  ningún test cubría más de una tool por respuesta, así que la duplicación
  pasaba en verde.

### Added

- **El span `llm.complete` lleva `cached_tokens`.** El provider ya los leía
  (`read_cached_tokens`) y `estimated_cost()` ya los descontaba, pero el dato
  no quedaba en ninguna parte: no estaba en el span y Nexus no tiene columna
  para él. Sin eso, `input_tokens` se lee como si todo se pagara a precio
  lleno y **cualquier optimización de prefijo es inverificable**. Medido
  contra Moonshot el 2026-09-04: cachea en bloques de 4096 tokens y llega al
  86-88% del prompt cuando el prefijo es estable.

### Added (Docs site)

- **Las integraciones tienen página** (`configuration/integrations`). El marco existe desde
  la 0.37.0 y el sitio no lo nombraba en ningún lado: doce manifiestos en el catálogo, el
  tipo de tool `integration`, la resolución de credenciales (bundle de Nexus →
  `config/connections.yaml` → ausente), cómo se escribe un `integration.yaml`, y —lo que
  cuesta caro no tener escrito— **la tabla de qué se ignora en silencio y con qué warning**:
  slug fuera del catálogo, sin `connection`, sin `actions`, acción inexistente, clave que
  este runtime no lee. Todas fallas que no rompen el despliegue.
- **El gate de confirmación tiene página** (`configuration/confirmation-gate`): qué cuenta
  como un sí, qué autoriza exactamente una confirmación (la tool Y sus argumentos), por qué
  una corrida re-entrante no puede confirmar, y los límites declarados —el aviso garantiza
  "se redactó", no "le llegó"—.
- `reference/core/builtin-tools`: faltaba `send_message` (0.40.0). El sitio decía 17 tools y
  son 18. Incluye lo que no es obvio: sólo funciona en una corrida despachada por Nexus,
  porque la credencial se acuña por invocación.
- `reference/api-endpoints`: `GET /v1/integrations` y `GET /v1/integrations/{slug}`, y el
  campo `connections` del body de `POST /v1/agents/{name}/run`.

### Changed (Docs site)

- `configuration/agent-yaml` documentaba `type: webhook` en su ejemplo de tools —un tipo que
  el runtime warnea y saltea desde la 0.35.0—. Ahora el ejemplo es una integración real, y
  la nota de tipos incluye `integration` y el warning de claves ignoradas de la 0.43.0.
- **La memoria conversacional estaba documentada con tres backends que el runtime no
  construye.** `agent-yaml` y `reference/core/memory-manager` mostraban `postgres` y
  `sqlite`, y el segundo además con una forma de config equivocada (`redis:` anidado en vez
  de `connection.url`). Seguir esa página daba un agente SIN memoria. Ahora dicen que el
  factory arma sólo `redis`, que `connection.url` no tiene default, y que el schema va
  adelante del factory.
- `StatusBadges` vuelve de `main`, donde se había mejorado sin volver nunca: la fila
  «Artifacts» ahora pone el badge del workflow de release **al lado** del badge de PyPI de
  cada paquete (`release-pypi`, `release-cli`, `release-orbit`, `release-node`,
  `release-glyph`). El sitio se despliega sólo desde `develop`, así que esa mejora no
  estaba publicada.
- Las versiones del sitio estaban cinco releases atrás: `ecosystem.ts` tenía el core en
  0.40.0. Se emparejan core (0.45.0), Glyph, ADK, CLI, Node y Orbit en `ecosystem.ts`,
  `getting-started/ecosystem` y las dos copias de `ECOSYSTEM_DEPENDENCIES`, cuya sección
  «main vs develop» describía un estado de hace cinco versiones y afirmaba que no había
  código nuevo desde la v0.40.0.

### Fixed

- **`[tool.commitizen] version` volvió a quedar atrás** (0.44.2 con el paquete en 0.45.0),
  la misma falla que la 0.44.2 dice haber cerrado. No está en `version_files`, así que nada
  la verificaba: `cz bump` la lee como versión ACTUAL, y desde 0.44.2 habría calculado
  0.45.0 —un tag que ya existe—. `tests/test_version_coherente.py` ahora compara las tres
  copias, no dos.

## [0.47.0] - 2026-09-01

### Added

- **Un handler de integración puede saber quién escribe.** La identidad de quien
  origina la llamada llegaba hasta el borde y ahí se perdía, así que un handler
  no podía distinguir a un contribuyente de otro y toda regla de identidad tenía
  que resolverse fuera del catálogo. Es lo que hace posible `mi_cuenta` de
  `praxis_alcaldia`, que no recibe a quién consultar **a propósito**: preguntarlo
  sería dejar que la conversación elija de quién son los datos.

## [0.46.2] - 2026-09-01

### Fixed

- **El `session_id` que llega al runtime ya viene prefijado por Nexus**, y el
  runtime lo volvía a prefijar. Un parser que lee desde el principio falla para
  TODOS los canales, y el síntoma engaña porque la sesión igual se rechaza.

## [0.46.1] - 2026-09-01

### Added

- **`mi_cuenta` devuelve también la tasa del día.** Sin ella el agente contesta
  en unidades de cuenta y quien pregunta necesita bolívares: el dato existía en
  el ERP y no llegaba a la conversación.

## [0.46.0] - 2026-09-01

### Added

- **`praxis_alcaldia`**, el vertical de recaudación municipal, entra al catálogo
  de integraciones: `mi_cuenta`, `consultar_clasificador` e `informar_pago`.
  Aparte del manifiesto `praxis` genérico a propósito —aquel sirve a cualquier
  cliente, éste nombra un dominio— y compartiendo su conexión y su credencial.

  `informar_pago` **no acredita** el pago: nadie vio un comprobante, así que deja
  un aviso para que la alcaldía concilie, y el prompt tiene que decirlo con esas
  palabras. Llamarla dos veces no duplica nada.

## [0.45.0] - 2026-08-28

### Added

- **`praxis_inmobiliaria`: la integración del vertical de alquileres**, con una
  sola acción, `informar_pago`. Registra en UNA llamada el pago que un
  inquilino dice haber hecho: crea el pago, deja la cuota como informada y
  anota la gestión. Existe por tres fallas medidas en dev con las tools
  genéricas de `praxis` en manos del agente, cada escritura con su propio gate
  de confirmación: tras el "SI" el re-llamado era una moneda al aire (una
  corrida escribió, otra contestó *"ya fue registrado"* con la tabla en cero),
  una carga de tres escrituras se cortaba en la primera, y dos "SI" seguidos
  duplicaban el pago. Un gate, una confirmación, una llamada idempotente.
- **`praxis_mecanicos`: `saldo_cliente` y `disponibilidad`.** Llega TARDE y ése
  es el punto: la plantilla `mecanicos-taller` de CLARUS declara esa integración
  desde que la vertical existe, y como no estaba en el catálogo el runtime la
  salteaba con un warning —*"declara la integración %r, que no existe en el
  catálogo — se ignora"*, `runtime/engine.py`, rama `integration`—. O sea que el
  agente del taller **nunca tuvo** esas dos herramientas, mientras su prompt le
  decía que usara `saldo_cliente` SIEMPRE para decir cuánto debe un cliente.
  Una integración inexistente es exactamente la clase de falla muda que el
  warning no alcanza a evitar: no rompe el despliegue, no rompe la corrida, y el
  modelo improvisa el número.

## [0.44.2] - 2026-08-25

### Fixed

- **El error del proveedor de modelo llega entero.** `complete` y `stream` de
  `OpenAICompatProvider` hacían `resp.raise_for_status()`, que descarta el
  cuerpo de la respuesta: httpx deja sólo `Client error '400 Bad Request' for
  url ...`, y ese texto es lo único que sube hasta quien invocó al agente. Las
  APIs compatibles con OpenAI mandan el motivo exacto en el cuerpo —qué campo
  del payload está mal, qué límite se pasó— y ahora se propaga. Costó
  descubrirlo: un agente en dev dejó de contestar y hubo que falsificar a mano
  seis hipótesis contra el proveedor vivo, teniendo el proveedor la respuesta
  exacta desde el primer intento. El cuerpo se recorta a 800 caracteres y sale
  de la respuesta, nunca del request (que lleva el prompt y la credencial).
- `[tool.commitizen] version` había quedado en `0.44.0` mientras el paquete iba
  por `0.44.1`. `cz bump` lee ese valor como versión actual, así que el próximo
  bump habría intentado re-emitir un tag existente.

### Known

- El mismo `raise_for_status()` pelado sigue en los adapters `centinela`,
  `vllm`, `llamacpp`, `ollama` y `hf_tgi`. Es el mismo defecto; no entraron en
  este cambio porque ninguno intervino en el despliegue que lo destapó.

## [0.44.1] - 2026-08-25

### Fixed

- **`0.44.0` nunca llegó a PyPI**: el bump tocó `pyproject.toml` y no
  `astromesh/__init__.py`, y el gate de la release corta con
  `Version mismatch`. La imagen Docker sí se publicó, así que el paquete quedó
  en 0.43.0 en PyPI y en 0.44.0 en Docker Hub. Las dos versiones ahora se
  emparejan y hay un test que lo sostiene.
- Un backend conversacional cuyo paquete no está instalado degrada a SIN memoria
  con un warning que nombra el extra, en vez de dejar al agente en `draft`. Un
  agente muerto por una dependencia de memoria es una falla mucho más grande que
  un agente sin memoria.
- `docker/Dockerfile` instala el extra `redis`, que su propio `config/agents/`
  necesita. Ojo: **son dos Dockerfiles** — el de la release es el de la raíz, y
  ya lo instalaba; el de `docker/` es el que construye el CI y estaba corto.
- El `agent.schema.json` permite `memory.conversational.connection`, que el
  factory EXIGE sin default: un manifiesto que de verdad funciona no validaba, y
  uno que validaba corría sin memoria.

## [0.44.0] - 2026-08-24

### Fixed

- **La memoria conversacional era código muerto.** `AgentRuntime._build_agent`
  construía el `MemoryManager` sin pasarle `conversation=`, y
  `build_conversation_backend` no lo llamaba NADIE. Con `_conversation` en
  `None`, tanto `build_context` como `persist_turn` no hacen nada
  (`astromesh/core/memory.py:93,138`) — y los spans `memory_build` y
  `memory_persist` reportan `ok`. Ningún agente tuvo memoria nunca, con ningún
  backend, y no había forma de darse cuenta sin leer el código.

  Medido con un agente de cobranzas sobre WhatsApp: encontraba la deuda de la
  persona en el ERP y al mensaje siguiente le volvía a pedir el teléfono, con
  `memory.conversational` bien declarado y Redis arriba y alcanzable.

  Un backend que el factory no sabe construir ahora degrada a SIN memoria con
  un **warning que lo nombra**, en vez de en silencio. No tira: es el mismo
  criterio que las claves de más en una tool — una parte del manifiesto que
  este runtime no entiende no vuelve inválido al agente entero, pero el
  operador tiene que poder verlo en el log del pod.

### Known

- `build_conversation_backend` sigue construyendo **sólo `redis`**, mientras
  `agent.schema.json` anuncia además `sqlite`, `postgres` e `in_memory`.
  Declarar uno de esos tres cae por el warning nuevo. El schema y el factory
  todavía no dicen lo mismo.

## [0.43.0] - 2026-08-21

### Added

- **Una clave que el runtime no lee deja de ignorarse en silencio**
  (`astromesh/runtime/engine.py`). `_build_agent` lee el tool_def con `.get()`,
  así que una clave desconocida no falla, no avisa y no hace nada. Ahora sale un
  warning que nombra el agente, la tool y las claves ignoradas.
- Ese silencio costó un release en CLARUS: la plantilla declaró `confirm` contra
  un runtime **0.32.0** que no lo conocía, el pod arrancó sano, y la escritura al
  ERP siguió sin gatear hasta que alguien entró al pod a mirar. **No arregla
  retroactivamente a un runtime ya desplegado** —eso es imposible— pero hace que
  el próximo campo no repita el episodio.
- Warning y no `raise`, por la misma razón que la rama del tipo no soportado que
  cerró este mismo modo de fallar en 0.35.0: una clave de más no invalida al
  resto del agente.
- `confirm` queda fuera del chequeo a propósito: mal puesto ya tiene un warning
  propio que explica por qué no gatea, y duplicarlo taparía el bueno.

Cazó un caso vivo al escribirse: la plantilla `atencion` de CLARUS le pone
`description` al tool de PRAXIS, y `register_integration_tool` usa la del
manifiesto de la integración, así que la del YAML nunca llegaba a ningún lado.

## [0.42.0] - 2026-08-21

### Added

- **El gate de confirmación** (`astromesh/runtime/confirmacion.py`): una acción
  declarada en `confirm:` dentro del tool de un agente **no se ejecuta** hasta
  que la persona conteste una palabra exacta. La 0.41.0 dejó dicho que el pedido
  de confirmación de PRAXIS era **blando** —`writes: true` alimentaba
  `requires_approval` y nadie lo leía—; esto es la contención dura.
- `ToolDefinition.needs_confirmation`, un campo **nuevo** al lado de
  `requires_approval`, que queda intacto. Gatear sobre `requires_approval` no
  servía: está en `true` para 15 acciones de 9 integraciones, incluida
  `whatsapp_send_text`, así que un agente pediría permiso antes de *responder un
  mensaje*.
- `ToolRegistry.get(name)`, accesor público para lo que los tests alcanzaban
  metiendo mano en `._tools`.
- **`praxis_cobranzas` en el catálogo de integraciones**
  (`integrations/catalog/praxis_cobranzas/integration.yaml`): las funciones del
  vertical de cobranzas quedan invocables por un agente. Un opcional ausente se
  **omite** del body anidado en vez de viajar como `null` — si viajara, un
  `capacidad_pago` nulo se leería del otro lado como capacidad cero y el agente
  diría "no tengo nada para ofrecerte" cuando la persona simplemente no dijo
  cuánto puede pagar.

### Changed

- **El chequeo compara el texto crudo del humano.** La decisión ocurre al entrar
  a `run()` sobre el `query` que la persona escribió, normalizado (minúsculas,
  sin acentos) contra un conjunto explícito: `si`, `confirmo`, `dale`, `ok`,
  `listo`. Al modelo nunca se le pregunta si hubo consentimiento.
- El pendiente guarda `(session_id, tool, hash de argumentos)`: confirmar un
  pedido de dos unidades no ejecuta uno de doscientas.
- **El aviso lo redacta el runtime**, no el modelo. La respuesta de una corrida
  con una propuesta pendiente nombra la tool y sus argumentos —claves ordenadas,
  tope por valor— y el modelo no puede suprimir esa línea.
- `Agent.run` y `AgentRuntime.run` aceptan `desde_humano` (default `True`),
  forzado a `False` en las dos entradas que no vienen de una persona.

### Fixed

- **Cuatro bypasses, cada uno reproducido antes de arreglarlo**: un sub-agente
  que se auto-confirmaba re-entrando a `run()` con un `query` escrito por el
  modelo; un solo "sí" que autorizaba N escrituras en la misma corrida (medido:
  3 POSTs); una propuesta que pisaba a otra sin confirmar, atando el
  consentimiento a algo que la persona nunca vio; y el modelo redactando la
  pregunta que el "dale" contestaba.

**Límites declarados:** el aviso garantiza "se redactó", no "le llegó". Una
corrida que lanza una excepción *después* de registrar el pendiente no alcanza a
avisar, y el pendiente sobrevive — acotado porque ese turno no se persiste. El
pendiente vive en memoria del proceso, indexado por sesión.

## [0.41.0] - 2026-08-18

### Added

- **PRAXIS en el catálogo de integraciones** (`integrations/catalog/praxis/`):
  tres acciones declarativas sobre el ERP AI-native de un cliente —
  `buscar_records`, `crear_record` y `actualizar_record`, genéricas sobre
  cualquier entidad. Cero código de runtime: el manifest declara los requests y
  `HttpActionExecutor` los ejecuta.
- El manifest **no trae `base_url`** a propósito: lo aporta la conexión del
  tenant, que es lo que permite servir a todos los clientes con un solo archivo.
  Un default acá le pegaría al ERP equivocado en silencio; sin él, la falta de
  URL falla con un mensaje claro.

### Notes

- Las dos acciones que mutan llevan `writes: true` y piden confirmación en su
  descripción, pero **ese pedido es blando**: `writes` alimenta
  `ToolDefinition.requires_approval` y hoy nadie lo lee. La contención dura es
  el alcance de la credencial que la conexión del tenant aporte.

### Added (Docs site)

- **Animaciones de scroll y transiciones** en la portada: los componentes del
  ecosistema (`EcosystemMap`, `StatusBadges`, `ReleaseRadar`) revelan sus
  elementos al entrar en el viewport vía `IntersectionObserver`. Sectores del
  mapa se dibujan con `stroke-dashoffset`, el panel lateral entra desde la
  derecha y las filas del tablero de estado se deslizan desde la izquierda con
  delays escalonados. Se activó Astro `ClientRouter` para transiciones suaves
  entre páginas. Todo respeta `prefers-reduced-motion`.
- **Mapa del ecosistema en la portada**, arriba de todo: una carta estelar donde
  cada sector del borde es una parte del stack (Author · Execute · Reach · Ship ·
  Operate · Models) y las pestañas son esa misma taxonomía. Elegir una pestaña
  enciende su sector y apaga el resto, así la vista «All» sigue siendo un mapa y
  cada pestaña sigue siendo una lista corta. Cada satélite abre un panel con su
  versión, su fecha y qué entró en ella.
- **Sección de Glyph** (`glyph/introduction`, `glyph/embedding`) más el bloque en
  la portada: el programa al lado de las olas que el compilador deriva de él, y
  el veredicto medido — como patrón de runtime cuesta +164% a +2839% más que
  ReAct; donde paga es con `spec.program`, sin llamadas al modelo. La página de
  configuración existente queda como «cómo prenderlo en un agente» y ahora
  aparece también dentro del grupo de Glyph, sin duplicar contenido.
- **Sección de Herald** (`herald/introduction`, `quickstart`, `whatsapp`,
  `api-reference`) más el bloque en la portada con el camino de un mensaje en
  las dos direcciones. Documenta lo que la propia README de Herald todavía da
  por bloqueado: `send_message` funciona desde astromesh v0.40.0 + Nexus v0.11.0,
  con el token por corrida.
- **Registro de releases** al pie de la portada: una fila por paquete, ordenada
  por fecha, con qué entró en su última versión. El punto es que nada acá se
  mueve en el mismo reloj.
- `src/data/ecosystem.ts`: un único registro de componentes (versión, fecha,
  grupo, acento, qué entró) del que leen el mapa, el registro de releases y los
  showcases de Cortex, Leia, Nexus, Node y OS.
- **Tablero de estado** al pie de la portada, en lugar de las tres filas sueltas
  de badges que sólo cubrían el core y el OS: una fila por repositorio, con la
  regla de color del sector al que pertenece — la misma taxonomía que el mapa.
  Las filas salen de `ecosystem.ts`, así un componente nuevo aparece acá el
  mismo día que aparece en el mapa. Los repos privados llevan versión y stack
  pero **no** badges de workflow: desde afuera se ven rotos, y un «passing»
  hardcodeado sería una afirmación que no podemos sostener.
- El mapa del ecosistema ahora tiene `id="ecosystem"`. Es un ancla pública: el
  primer badge de cada README de la suite vuelve acá.
- **Prisma en el mapa y en el sitio** (`prisma/introduction`), con la marca
  `inDevelopment` que le falta a todo lo demás: se dibuja con borde punteado y
  «in dev» en vez de una versión, el panel avisa que no hay nada para instalar,
  y queda **fuera** del registro de releases — un registro de releases lista
  releases. El título sigue contando 13 piezas shippeadas aunque el gráfico
  dibuje 14. La página compara Prisma contra Orbit y dice qué no es verdad
  todavía, incluida la fila de tools de su matriz de cobertura.

### Changed (Docs site)

- El README del core: badge de capa, Glyph en la tabla de patrones (eran seis,
  son siete), Herald en «Messaging Channels», y la tabla de ecosistema
  reescrita por capa y **sin columna de versiones** — se desactualizaba al día
  siguiente de cada release. Las versiones viven en el mapa y su registro.

### Fixed (Docs site)

- Starlight referenciaba su favicon por defecto, `/favicon.svg`, que este sitio
  no tiene: era un 404 en **las 104 páginas**. Ahora apunta al logo que ya
  estaba en `public/`.
- El ítem «Astromesh Node (service)» del sidebar de Deployment usaba `link:` con
  la base ya incluida, y Starlight le antepone la base otra vez: el enlace salía
  a `/astromesh/astromesh/node/introduction/` en **las 102 páginas** del sitio.
  Pasa a `slug:`.
- Versiones y descripciones vencidas en la portada: Nexus decía v0.3.0 y se
  describía como un operador de Kubernetes con CRDs `NexusTenant` —diseño del que
  el propio doc dice que se apartó—, Cortex v0.12.0, Leia v0.1.0, OS v0.4.0 y
  Node v0.18.0. Todas salen ahora del registro de componentes.
- El acento de Nexus (esmeralda) chocaba con el de Herald; Nexus pasa a ámbar,
  el color que el mapa le da a «Operate».

### Changed (Release coordination)

- **astromesh-adk 0.3.0**: sube la dependencia mínima de `astromesh` a
  `>=0.40.0` para sincronizar con el core/runtime actual.
- **astromesh-cli 0.3.0**: sube la dependencia mínima de `astromesh` a
  `>=0.40.0`.
- **astromesh-node 0.1.2**: sube `astromesh>=0.40.0` y `astromesh-cli>=0.3.0`;
  actualiza los ejemplos de instalación del README.
- **astromesh-orbit 0.4.1**: liberación alineada con la ronda de paquetes; no
  cambian dependencias del core.
- **astromesh-glyph 0.1.2**: salta a `0.1.2` porque el tag `glyph-v0.1.1` ya
  existía apuntando a una revisión revertida; se mantiene sin dependencias de
  runtime.
- README raíz: agrega badges de PyPI/TestPyPI para `astromesh-cli`, badge de
  GitHub release para `astromesh-node`, y deja documentado que `astromesh-glyph`
  todavía no se publica en PyPI.

## [v0.40.0] - 2026-08-06

### Added (Backend)

- Builtin tool `send_message`: un agente puede alcanzar a una persona por WhatsApp
  (o cualquier canal que sirva Herald) en medio de una corrida, no sólo contestar a
  quien le escribió. Sale por Nexus (`POST /api/v1/runs/messages/send`), que encola
  en el outbox de Herald y contesta un id — la entrega es asincrónica, así que un
  éxito quiere decir «encolado», no «entregado».
- La credencial no la configura el agente ni vive en este pool: Nexus acuña un token
  por invocación y lo baja en el context de la corrida bajo `_nexus_run_token`. El
  pool de runtimes es compartido entre tenants, así que darle secretos por tenant
  sería juntar la llave de todos en un proceso; este token vale para un tenant, una
  capacidad y una corrida, y muere con ella. No hay nada que rotar.
- `ASTROMESH_NEXUS_URL` (y `nexusURL` en el chart): dónde vive Nexus. Es
  configuración del pool porque Nexus no puede afirmar su propia dirección desde
  dentro del context. Sin ella la tool contesta que no está configurada.

### Changed (Backend)

- El context de la corrida baja a las builtin tools. Antes la clausura que envuelve
  a una builtin tool se armaba al cargar el agente y pasaba `session_id=""` fijo:
  ninguna builtin tool podía saber en qué sesión estaba, ni recibir nada propio de
  la corrida. Ahora `ToolRegistry.execute` le pasa la sesión y los secretos de la
  corrida a los handlers que lo piden (`wants_run_context`), al lado de los
  argumentos y nunca dentro: los args se persisten en la traza, y una credencial ahí
  quedaría escrita en disco.

## [v0.39.0] - 2026-08-04

> **`pip install astromesh[all]` no resuelve en esta versión.** El extra `glyph`
> referencia `astromesh-glyph`, que todavía no está publicado en PyPI —falta
> registrar su trusted publisher—, y `all` incluye a `glyph`. Hasta que el paquete
> se publique, instalá los extras que necesites por nombre en vez de `all`, o usá
> `uv sync --extra all` dentro del monorepo, donde resuelve por path source.
> Seguimiento en `docs/DEBT.md`.

### Added (Backend)

- Extra opcional `glyph` y adapter `PatternCapabilities`, que expone las tools de un
  agente y una capacidad sintética `ask` al lenguaje de acción `astromesh-glyph`.
- `GlyphPattern`: patrón de orquestación que pide un programa Glyph al modelo, lo
  compila, lo ejecuta con las sentencias independientes en paralelo y repara hasta
  dos veces devolviendo el estado parcial al modelo.
- `pattern: glyph` disponible en `spec.orchestration` de cualquier agente. Si el extra
  `glyph` no está instalado, el agente cae a `react` con un warning en vez de fallar
  el bootstrap — **salvo que declare `spec.program`**, porque degradar un programa fijo
  a `react` cambia el costo de la corrida en dos órdenes de magnitud.
- Benchmark `bench/glyph/`: mide `pattern: glyph` contra `pattern: react` sobre
  escenarios de `autolink-parts` y `support-agent` con tools mockeadas deterministas,
  reportando tokens, llamadas al modelo, latencia, correctitud y tasa de programas
  inválidos. Corre nightly.
- `GlyphPattern(program=...)`: un agente puede traer su programa Glyph ya escrito y
  ejecutarlo con **cero llamadas al modelo**. El 98% del costo del patrón era el
  modelo reescribiendo el mismo programa en cada corrida. El programa lee `query` y
  `context` (el del llamador) como variables predefinidas.
- El resultado del patrón expone `glyph.program` con el texto del programa que
  corrió, para poder capturar el que el modelo generó y fijarlo en el YAML.
- `spec.program` en el YAML de un agente: el programa Glyph se compila contra el
  catálogo de tools **al cargar el agente**, así que un programa roto es un fallo de
  despliegue con línea y mensaje y no un error en la primera consulta. Declararlo con
  un `pattern` distinto de `glyph` también impide cargar.
- Agente de ejemplo `acuse-programa` en `config/agents/`: sella la recepción de una
  solicitud con la hora local y la UTC en paralelo, con tools `builtin` que corren sin
  red, y se ejecuta de punta a punta sin tocar el modelo.
- `AgentRuntime.agent_error(name)` y el campo `error` en `GET /v1/agents`: por qué un
  agente quedó en `draft` al arrancar deja de vivir sólo en el log.

### Fixed

- El `context` que recibe `agent.run()` ahora llega a los patrones de orquestación,
  bajo la clave reservada `_caller_context`. Antes sólo se usaba para renderizar el
  prompt, así que un patrón no tenía forma de leer los parámetros de la invocación.
- **Fuga de credenciales por `_caller_context`.** Las claves con prefijo `_` del context
  del llamador son reservadas del runtime y ahora se filtran antes de llegar al patrón.
  `_provider_override` lleva la API key del header `X-Astromesh-Provider-Key`: un
  programa Glyph que la pasara como argumento de una tool la escribía en la traza —lo
  que el propio `tool_fn` declara prohibido— y un `ask(..., context=context)` la
  serializaba al proveedor del modelo.
- Un `spec.program` que no compila devuelve **400** con el mensaje del compilador en
  `POST /v1/agents/{n}/deploy`, en vez del 500 crudo que salía porque `GlyphError` no
  hereda de `ValueError`.
- Un fallo de ejecución con programa fijo devuelve el **estado parcial**: `steps` trae
  las llamadas que sí corrieron y `glyph.capability_calls` las cuenta. Antes reportaba
  `0` y `steps` vacío aunque hubieran corrido tools de verdad.
- La variable `query` de un programa Glyph es texto también en una consulta multimodal;
  antes llegaba como la lista cruda de partes, contra lo que documenta la guía.

## [v0.38.1] - 2026-07-29

### Fixed

- **Import circular que impedía publicar v0.38.0.** `chain.compiler` importaba
  `workflow.models`, lo que ejecuta `workflow/__init__`, que importa `workflow.loader`, que
  volvía a `chain.compiler` por el prefijo reservado — y lo encontraba a medio inicializar.
  `from astromesh.runtime.engine import AgentRuntime` como primer import reventaba con
  `ImportError`. El prefijo vive ahora en `astromesh/chain/naming.py`, un módulo sin un solo
  import. La suite no lo veía porque para cuando corre el primer test el orden de imports ya
  está resuelto: se agrega `tests/test_import_entrypoints.py`, que importa cada entrada
  pública en un intérprete limpio, igual que el smoke test del release.

## [v0.38.0] - 2026-07-29

Encadenamiento declarativo de agentes: un agente declara en su propio YAML qué otros
disparar al terminar y bajo qué condiciones, y eso se compila a un workflow que el motor
existente ejecuta. Para que las condiciones sean confiables se suma `spec.output_schema`,
la salida estructurada y validada del agente. Además, el `WorkflowEngine` —que existía,
estaba testeado y no se instanciaba nunca fuera de los tests— por fin queda cableado.


### Added (Backend)

- **Agentes**: nuevo `spec.output_schema` — el agente declara la forma de su salida y el
  runtime la parsea y valida en `result["data"]`, junto a la `answer` en prosa que queda
  intacta. Acepta la misma taquigrafía YAML que los `parameters` de las tools. Un fallo de
  validación no corta la corrida: deja `data` en `None` y describe el problema en
  `data_error`.
- **Workflows**: los pasos aceptan `when`, una condición Jinja que si da falso deja el paso
  en `skipped` y sigue con el resto. A diferencia de `switch` + `goto` (que ejecuta una rama
  y termina el workflow), permite que varios pasos condicionales convivan en una corrida.
  Con `strict_conditions: true` una condición que referencia un campo inexistente falla el
  paso en vez de evaluarse como falsa en silencio.
- **Workflows**: `on_error: continue` registra el error del paso y sigue con el resto de la
  corrida, para efectos secundarios opcionales. El default sin declarar sigue cortando.
- **Workflows**: nuevo tipo de paso `parallel` — corre una lista de sub-pasos a la vez y
  mergea sus salidas al contexto, cada una direccionable por su nombre. Los sub-pasos son
  pasos completos, así que `when`, `retry`, `timeout_seconds` y `on_error` andan por rama.
- **Agentes**: nuevo `spec.chain` — un agente declara qué otros agentes disparar al terminar
  y bajo qué condiciones. Disparan todos los eslabones que matcheen; `mode: sequential |
  parallel` decide cuándo corren y una regla `default` cubre el caso en que ningún `when`
  matcheó. Se compila a un workflow al arrancar, así que un ciclo, un `max_depth` excedido o
  un agente inexistente impiden el arranque con la ruta completa en el mensaje, en vez de
  fallar a mitad de una corrida.
- **API**: `POST /v1/agents/{name}/run` ejecuta la cadena del agente y devuelve el bloque
  `chain` con el estado de cada eslabón (`success`, `error`, `skipped` con su motivo). La
  `answer` sigue siendo la del agente invocado, así que los clientes existentes no cambian.
- **API**: nuevo `GET /v1/agents/{name}/chain` — el grafo expandido de la cadena, sin
  ejecutar nada. Es un artefacto de tiempo de compilación.

### Fixed

- **Workflows**: el `WorkflowEngine` ahora se instancia en el lifespan de la API. Antes nunca
  se cableaba fuera de los tests, así que `/v1/workflows/` devolvía una lista vacía y ningún
  workflow definido en `config/workflows/` llegaba a ejecutarse.
- **Workflows**: los pasos de tipo `agent` heredan el `trace_id` y la sesión de la corrida.
  Antes cada paso generaba una sesión nueva y no propagaba `parent_trace_id`, así que un
  workflow aparecía en el timeline como corridas sueltas sin relación entre sí.
- **Ejemplos**: el `when` de `config/workflows/example.workflow.yaml` referenciaba
  `output.data.score` sin que ningún agente declarara `data`, así que nunca podía dar
  verdadero y —por `_SilentUndefined`— caía al `default` sin señalar el problema.
  `sales-qualifier` ahora declara ese campo en su `output_schema`. El mismo workflow
  referenciaba `web-researcher` y `email-composer`, que tampoco existían: se agregaron.

## [v0.37.0] - 2026-07-25

Marco de integraciones declarativas: un `integration.yaml` se convierte en tools de agente,
con credenciales inyectadas por corrida (el core nunca las almacena ni las refresca). Ocho
integraciones en el catálogo. Además, el gate de CI deja de moverse solo: ruleset de ruff
declarado y `uv.lock` versionado.

### Added (Backend)

- Marco de integraciones: modelos y validación del manifest `integration.yaml`.
- Marco de integraciones: interpolación restringida de `{param}` con guardia anti-traversal.
- Marco de integraciones: esquemas de autenticación bearer, header, query, basic y none.
- Marco de integraciones: clasificación de errores (`error_kind`) del contrato con Nexus.
- Marco de integraciones: carga del escape `handler: python:modulo:funcion`.
- Marco de integraciones: catálogo auto-descubierto en `astromesh/integrations/catalog/`.
- Marco de integraciones: resolución de credenciales por corrida (bundle de Nexus) con
  respaldo en `config/connections.yaml`.
- Marco de integraciones: ejecutor HTTP declarativo con paginación cursor/offset, selección
  de respuesta y escape a handlers Python.
- `ToolType.INTEGRATION`: las acciones de integración se registran y ejecutan como tools,
  resolviendo credenciales por corrida.
- YAML de agentes: `type: integration` con `connection` y allowlist de `actions`.
- `AgentRuntime.run()` acepta `connections`: bundle de credenciales por corrida, propagado
  a los agentes-como-tool.
- `GET /v1/integrations` y `GET /v1/integrations/{slug}`: catálogo con acciones y
  credenciales requeridas.
- `POST /v1/agents/{name}/run` acepta `connections`.
- Integración `http`: cliente genérico para APIs internas, con base_url y auth por conexión.
- Integración `whatsapp`: envío de texto y plantillas, y resolución de media, sobre Meta
  Graph API.
- Integración `google_drive`: listar, buscar y leer metadatos de archivos, y subida por
  sesión resumable.
- Span `integration.call` con slug, acción, status y `error_kind`.
- Integración `instagram`: listar y leer media, comentarios, y publicar fotos
  (contenedor + publicación encadenados en un handler).
- Integración `facebook`: publicaciones y comentarios de una página, y publicar en el feed.
- Integración `gmail`: listar y leer mensajes, etiquetas, y enviar correo (MIME RFC 5322
  en base64url vía handler).
- Integración `google_sheets`: leer, sobrescribir y agregar filas. Enteramente declarativa.
- Integración `tiktok`: perfil, listado de videos y publicación por URL.
- `pagination.cursor_in`: el cursor puede viajar en el cuerpo, no sólo en la query
  (lo necesita TikTok y cualquier API que pagine sobre POST).

### Fixed

- **`uv.lock` se versiona** (raíz, `astromesh-node/`, `astromesh-cli/`, `astromesh-orbit/`) y
  CI instala con `uv sync --locked` en los seis sitios que resolvían dependencias. Sin lock,
  CI resolvía fresco en cada corrida y cualquier dependencia podía romper el gate sin que
  nadie tocara el código. `--locked` además falla si un `pyproject.toml` cambió sin
  re-lockear, en vez de resolver por su cuenta y ocultarlo.
- CI se ponía en rojo por calendario y no por commits: `uv.lock` estaba en `.gitignore` y CI
  resolvía dependencias frescas en cada corrida, así que ruff 0.16.0 —que amplió su ruleset
  por defecto— entró solo y sumó 259 hallazgos sin que cambiara una línea. El core y Orbit
  declaran ahora `[tool.ruff.lint] select` explícito: el gate deja de heredarse del default
  del linter, así que una versión nueva no puede ampliarlo sola. Se adoptó 0.16 y se quitó
  el techo. Las dos reglas excluidas (`PLW0603`, `N818`) llevan el motivo escrito al lado.
- Los loaders de RAG, de recursos RAG y de workflows descartaban en silencio cualquier
  archivo inválido: un YAML mal escrito hacía desaparecer el pipeline sin dejar rastro
  para diagnosticarlo. Ahora registran cuál se omitió y por qué.
- `predict()` del registro de modelos devolvía `None` para un formato que `load` no
  instancia (`SAFETENSORS` llega a `READY` sin instancia), así que el llamador no podía
  distinguirlo de una predicción vacía. Ahora levanta.
- Las tools de archivo leían y escribían bloqueando el event loop que además atiende la
  API: un archivo grande frenaba a todas las corridas en vuelo. Pasan por
  `asyncio.to_thread`.
- Los turnos de conversación se fechaban con `datetime.utcnow()` (naive). La columna de
  Postgres es `TIMESTAMPTZ` y venía asumiendo UTC en silencio. Ahora se usa
  `datetime.now(UTC)`; los backends de texto guardan el offset explícito y
  `fromisoformat` sigue leyendo las filas viejas.
- Dos `except` mentían sobre lo que atrapaban: `(KeyError, Exception)` y
  `(json.JSONDecodeError, Exception)`, donde el segundo miembro absorbe al primero.
- 24 excepciones se re-lanzaban dentro de un `except` sin encadenar, perdiendo el
  traceback original.
- Orbit: `provision`/`eject` creaban el directorio con un `mkdir` bloqueante dentro de la
  corrutina, y el test de config esperaba `Exception` a secas —cualquier fallo del parseo
  lo daba por bueno—; ahora espera `ValidationError`.

- `GET /v1/tools` devolvía una lista vacía fija; ahora reporta builtins y acciones de
  integración.
- `docs/CONFIGURATION_GUIDE.md` no documentaba el tipo de tool `integration`.

### Changed

- `writes` en el manifest pasa a ser tri-estado (`true`/`false`/no declarado). Las acciones
  con método mutante deben declararlo explícitamente; leer por POST es legítimo y ya no
  obliga a marcar una escritura falsa. Los consumidores usan `ActionSpec.mutates`.
- Un campo opcional del body o de la query cuyo argumento no llegó ahora se omite en vez
  de fallar la acción entera.

- Normalización de parámetros de tools mudada a `astromesh/core/schema.py` para compartirla
  entre el loader de agentes y el marco de integraciones.
- `pytest.raises(ValueError)` sin `match=` en 8 tests: cualquier `ValueError` del camino los
  daba por buenos. Ahora verifican el mensaje real.
- Los esquemas de tools (`parameters`, `config_schema`) se anotan `ClassVar`, que es lo que
  son. Los enums `str, Enum` pasan a `StrEnum`.

## [v0.36.0] - 2026-07-21

### Added (Core)
- **`usage.by_model`: desglose de consumo por modelo en cada corrida.** Una sola
  invocación toca habitualmente varios modelos —patrones que consultan a más de uno
  (supervisor, pipeline, swarm, parallel_fan_out), enrutamiento por rol, y fallback entre
  proveedores— y el campo plano `usage.model` no tiene un valor correcto posible en ese
  caso. `usage_from_trace` ahora agrupa el consumo por `(provider, model, role)` y reporta
  `calls`, `tokens_in`, `tokens_out` y `cost` de cada uno, ordenado por consumo
  descendente. Los campos planos se conservan como totales. Lo reciben por igual
  `POST /v1/agents/{n}/run` y el WebSocket, que ya compartían la función.
  El campo se declara como `usage.by_model` en el modelo de respuesta de
  `POST /v1/agents/{n}/run` (`ModelUsage`), y el WebSocket lo publica en el diccionario de
  `usage` sin cambios adicionales.

### Fixed (Core)
- **Los pipelines de RAG ya no se pierden cuando el runtime arranca sin agentes en disco.**
  `bootstrap()` salía temprano al no encontrar `config/agents/`, y esa salida ocurría antes
  de cargar `config/rag/*.rag.yaml`. Un runtime administrado por API —que arranca vacío y
  recibe sus agentes por `POST /v1/agents`— quedaba con `_rag_specs` vacío de forma
  permanente, así que ningún agente registrado después podía resolver su `knowledge_base`.
  La carga de RAG ahora ocurre antes de esa salida.
- **Los templates de prompt de un agente ya no pisan los de otro.** `PromptEngine` es una
  única instancia compartida por el runtime y `_build_agent` registraba los
  `prompts.templates` de cada agente por nombre pelado: dos agentes que declararan un
  template homónimo colisionaban, y ganaba el último construido. El registro ahora lleva
  el nombre del agente como alcance. Defecto latente —ningún camino de ejecución lee hoy
  esos templates— cerrado antes de que un runtime multi-agente lo vuelva alcanzable.
- **`usage.model` ya no vuelve vacío con proveedores nativos.** `usage_from_trace` leía el
  modelo solo de `metadata.model` —la forma que usan los proveedores externos heredados—
  mientras que el runtime lo escribe como atributo directo del span `llm.complete`. Toda
  corrida sobre un proveedor nativo reportaba `"model": ""`, en `POST /v1/agents/{n}/run`
  y en el WebSocket por igual. Ahora se lee el atributo directo, con prioridad sobre el
  heredado.
- **`parameters` in an agent's model block now reaches the `openai_compat` provider.**
  The twin of the `timeout` gap fixed in v0.35.1, found while auditing whether that key
  was the only one the three branches treated differently. It was not, and this one was
  broken in two layers at once: `build_candidate_provider()` never passed `parameters` on
  the `openai_compat` branch, and `OpenAICompatProvider` never read it either — so a
  per-model `temperature` / `max_tokens` / `top_p` declared in the agent YAML was accepted
  by the schema, which documents it as "passed verbatim to the provider", and then
  silently discarded. Only the `litellm` branch honoured it. Configured parameters now
  merge into the request body for both `complete()` and `stream()`, with per-call kwargs
  taking precedence — the same `{**self.parameters, **kwargs}` order LiteLLMProvider
  already used, so the two sources behave identically rather than merely both working.
  (`astromesh/providers/openai_compat.py`, `astromesh/runtime/engine.py`)
- **`parameters` now reaches `ollama` too, in the nested `options` object its API
  actually reads.** The last of the three branches, and the one that was wrong in a way
  copying the others would not have fixed: ollama's native `/api/chat` takes sampling
  parameters under `options`, and `additionalProperties` means anything left at the top
  level is accepted and ignored rather than rejected. The provider had been merging every
  kwarg into the top level, so per-call `temperature` was already being dropped on the
  floor before `parameters` was ever wired up. Sampling keys are now routed into `options`
  under ollama's own spelling — `max_tokens` becomes `num_predict`, the one name the agent
  schema spells the OpenAI way — while ollama's genuine top-level fields (`format`,
  `keep_alive`, `think`) stay where the API expects them. Names verified against the
  `ModelOptions` schema in ollama's API reference rather than inferred from the other
  providers; that check also turned up `presence_penalty` and `frequency_penalty`, which
  the agent schema permits but ollama's native surface does not define (they exist only on
  its OpenAI-compat `/v1` endpoint), so declaring one now logs a warning naming it instead
  of dropping it in silence. `options` is omitted entirely when no parameters are set, so
  models keep their Modelfile defaults.
  **Behaviour change worth knowing about:** five of the seven agents this repo ships
  declare `temperature`/`max_tokens` on an ollama model and none of them had ever taken
  effect. They do now — `astromesh-copilot` (0.3), `autolink-parts` (0.1),
  `sales-qualifier` (0.3), `support-agent` (0.2) and `whatsapp-assistant` (0.4) were all
  running on ollama's default temperature of 0.8, and their `max_tokens` now caps output
  where nothing capped it before. This is what the YAML always asked for, but it is a real
  change in what those agents do.
  (`astromesh/providers/ollama_provider.py`, `astromesh/runtime/engine.py`)

### Added (Core)
- **A model block that declares a key its source ignores now says so.** All three bugs
  above shared one shape — a key the schema accepts, the wiring drops, and nobody is told
  — and the only defence was someone reading the three branches side by side, which is
  what nobody did for 35 releases. `build_candidate_provider()` now knows which keys each
  source consumes and warns about the rest, naming the source and the keys. Only non-None
  values count: `resolve_block()` injects `endpoint`/`contract`/... as None for every
  source, and warning on those would fire for every `providerRef` block and teach everyone
  to tune the warning out. It finds live cases already — `endpoint` means nothing to
  `litellm`, which routes on the model prefix, and `timeout` means nothing to `centinela`.
  Verified silent against all seven agents this repo ships.
  (`astromesh/runtime/engine.py`)
- **The `temperature` / `max_tokens` top-level shorthand actually works now.** The schema
  has always described both as "top-level shorthand for parameters.<name>" and nothing
  ever read them; they were one more silently dropped key. They now fold into `parameters`
  for the sources that take parameters, with an explicit entry under `parameters` winning.
  (`astromesh/runtime/engine.py`)

### Fixed (VS Code extension)
- **The agent schema and the runtime now agree, in both directions.** The schema had drifted
  far enough to be actively misleading. It advertised four sources — `vllm`, `llamacpp`,
  `huggingface`, `onnx` — that `build_candidate_provider()` has no branch for: the provider
  classes exist but nothing instantiates them, so an agent declaring one passed the editor
  and was dropped at load with "not registered; skipping". Those are gone. In the other
  direction it forbade keys the runtime reads (`source`, `api_key`, `providerRef`, and
  centinela's `endpoint_name`/`contract`/`invalid_policy`/`max_retries`) and rejected the
  entire per-role model schema (`default`, `roles`) shipped in v0.29.0, plus legacy `extra`
  — so `role-router-demo.agent.yaml`, an agent in this repo, showed as invalid in-editor.
  All declared now, with a `roleConfig` definition for the role blocks.
  New tests hold both directions shut: every agent the repo ships must validate against the
  schema, the schema may not offer a source the engine cannot build, and it may not forbid a
  key the engine consumes. Confirmed the guards fail on the exact regressions they describe.
  (`vscode-extension/schemas/agent.schema.json`, `tests/test_agent_schema.py`)

### Changed (Astromesh Forge)
- **Forge is gated in CI for the first time** (`test-forge`), and its lint is green again.
  Nothing had ever run Forge's build, tests, or lint, so its lint sat red since 2026-03-30
  (18 errors) while the build and its 20 tests stayed green — the same blind spot the Orbit
  suite had before `test-orbit`. Adds the missing `test` script (vitest, jsdom and 5 test
  files were present with no way to run them via npm), resolves the four lint errors that
  TypeScript and the existing tests can prove safe, and documents the 16 remaining
  `react-hooks` violations in place, each with the idiomatic fix it defers. Those 16 change
  React runtime behaviour in components with no test coverage; refactoring them without a
  net is what this gate exists to prevent, so they get their own spec. Forge → 0.24.0.
  (`astromesh-forge`, `.github/workflows/ci.yml`)

## [v0.35.1] - 2026-07-19

### Fixed (Core)
- **`timeout` in an agent's model block now reaches the `openai_compat` provider.**
  `build_candidate_provider()` passed `timeout` through on the `ollama` and `litellm`
  branches but omitted it on the `openai_compat` / `openai` / `azure_openai` branch, so
  `OpenAICompatProvider` never found the key and pinned every HTTP client to its 120s
  default regardless of what the agent declared. Reasoning models, whose time-to-first-token
  scales with how much work a single turn asks for, hit that ceiling and failed with a
  generic `ModelProviderError: The LLM request timed out.` — while the error's own hint
  ("Increase timeout in provider config") pointed at a knob that did not exist for this
  source. `spec.orchestration.timeout_seconds` is a different clock and does not move it.
  The VS Code agent schema (`$defs/modelConfig`, `additionalProperties: false`) did not
  declare `timeout` either, so the now-working key would have been flagged in-editor; it is
  declared there now. Tests cover `timeout` propagation and its 120s default across all
  three branches together — the divergence went unnoticed because no test compared them.
  (`astromesh/runtime/engine.py`, `vscode-extension/schemas/agent.schema.json`)

## [v0.35.0] - 2026-07-17

### Added (Core)
- **`type: client` — a tool the runtime announces to the model but does not execute.**
  Some tools have no Python-side action: the point of the call is the call itself —
  "show this chart," "open this form" — and what it means is the consumer's business,
  not the runtime's. `register_client_tool()` registers one; it reaches the model
  through `get_tool_schemas()` like any other tool, and when the model calls it,
  `ToolRegistry.execute()` returns `{"ok": True}` without running anything. The call
  itself is the product: it reaches a consumer live through `AgentRuntime.run`'s
  `on_event` (`{"type": "tool_call", ...}` / `{"type": "tool_result", "ok": true}`,
  the streaming contract v0.34.0 added) and afterwards through
  `AgentRunResponse.steps` (`action`/`action_input`). With nobody listening, a client
  tool is a silent no-op — that's correct, not a bug: the runtime's job is to
  announce and record the call, not to guess what it should do.
- Agent YAML can now declare `type: client` tools under `spec.tools`, alongside the
  existing `builtin` and `agent` types.

### Fixed
- **The YAML loader silently discarded any tool it didn't understand.** `_build_agent`'s
  tools loop only had branches for `builtin` and `agent`; every other type — including
  `internal`, the default when `type` is omitted — fell off the end of the `if`/`elif`
  chain and vanished: never registered, never reaching the model, never logged. An
  agent could ship with a tool nobody could call and nothing would say so. It now logs
  a `WARNING` naming the agent, the tool, and the unsupported type. It still doesn't
  raise — raising would stop `bootstrap()` for every existing YAML that declares
  `internal` — but from 1.0 this becomes an error.
- **Three shipped example agents (`sales-qualifier`, `autolink-parts`) had been
  silently carrying phantom tools since before this fix existed.** `lookup_company`,
  `search_parts` and `get_quote` all declared `type: internal`, a type the loader has
  never been able to load from YAML (a YAML file cannot supply a Python handler). They
  now declare `type: client` and actually register — which means these agents'
  tool-calling behavior changes: the model can now see and call tools it silently
  couldn't before. The same bug was independently shipping in 7 of the 15
  `config/templates/*.template.yaml` files served at `/v1/templates` (10 phantom
  tools total) — fixed the same way.
- **YAML-authored `parameters` reached the model as invalid JSON Schema.** Every
  shipped agent YAML writes tool parameters in a shorthand (`{param_name: {type,
  description}}`) rather than real JSON Schema (`{type: object, properties: {...}}`).
  `register_client_tool` passed it through untouched, so a strict provider (Anthropic's
  `input_schema`, OpenAI strict mode) would reject the whole request with a 400 the
  moment an agent declared a `client` tool with parameters — not just fail that one
  tool. `client` is the first tool type where YAML `parameters` reach the model
  verbatim (`builtin` uses the tool instance's own schema; no shipped `agent` tool
  declares `parameters`), which is why this had gone unnoticed. Added
  `_normalize_tool_parameters()` in `astromesh/runtime/engine.py`, wired into the
  `client` branch of the tools loop, which wraps the shorthand into valid JSON Schema
  and passes an already-valid schema through unchanged.
- Corrected `docs/CONFIGURATION_GUIDE.md`, `docs-site`'s Agent YAML reference and
  first-agent tutorial, and `vscode-extension/schemas/agent.schema.json`, all of which
  documented or validated against a tool `type` list (`internal | mcp | webhook | rag`)
  that has never been loadable from an agent YAML file — while omitting `builtin` and
  `agent`, which are. All four now agree: `builtin`, `agent`, `client`.

### Notes
- **Behavior change for existing deployments.** Any agent YAML already declaring
  `internal`, or any other unsupported `type`, now emits a `WARNING` at load time where
  it previously loaded in total silence. The tool is still skipped, not an error — but
  the log volume and content change is real for anyone running such a YAML today.
- **Behavior change for `sales-qualifier` and `autolink-parts`.** Their tools were
  inert before this change (declared, never registered, never callable) and are real,
  visible, callable tools after it. Anyone running these example agents should expect
  the model to now see and call `lookup_company`, `search_parts` and `get_quote`.
- A `client` tool has no way to signal delivery or failure back to the model — it
  cannot know whether a consumer was listening. `{"ok": True}` is deliberately the only
  answer; ReAct needs *an* observation to continue, and the model already wrote the
  arguments the consumer needs.

## [v0.34.0] - 2026-07-16

### Added (Core)
- **A run is now observable while it happens.** `AgentRuntime.run()` and `Agent.run()` accept an
  optional `on_event` callback and emit `{"type": "token", "content"}` as each model completion
  returns, plus `{"type": "tool_call", "id", "name", "arguments"}` **before** a tool executes and
  `{"type": "tool_result", "id", "ok"}` after it returns or raises. Until now a tool call was only
  visible *after* `run()` returned, in `steps` and the trace — there was no way to watch a run in
  progress. `on_event` is synchronous (`Callable[[dict], None]`), mirroring `ChannelEventBus.emit()`;
  a callback that raises is logged and swallowed, because an observer must never be able to break
  the run it observes. `id` is a uuid4 per call, so a consumer can pair a result with its call.

  It works for **every** orchestration pattern without touching any of them: all six receive the same
  `model_fn`/`tool_fn` closures, which `Agent.run()` builds once, so wrapping those two covers ReAct,
  Plan&Execute, Pipeline, Parallel Fan-Out, Supervisor and Swarm — and any pattern added later.
  Note that Supervisor and Swarm use `tool_fn` for agent-to-agent delegation, so under those patterns
  a `tool_call`'s `name` is an **agent** name, not a conventional tool.

  `on_event` defaults to `None`, and without it behavior is byte-for-byte what it was.

### Fixed (API)
- **`/v1/ws/agent/{agent_name}` was a stub and never called the runtime.** It echoed
  `[WebSocket] Received: {query}` back — the placeholder had been there since the endpoint was added.
  It now runs the agent and streams the run's events as they happen, framed by `status` / `done` /
  `error`. Events are forwarded while the run is still in flight; the forwarding loop exits only once
  the run has finished *and* the queue is drained, so the tail of a run can't be lost. A client that
  vanishes cancels the run at the next send attempt, rather than leaving an agent spending on a socket
  nobody reads. Malformed client JSON now yields an `error` event instead of killing the connection.
- **`main.py`'s lifespan never wired `ws.set_runtime`**, so the endpoint would have had no runtime in
  production even once wired.
- **The WebSocket handler leaked sockets** from `ConnectionManager` on any exit other than
  `WebSocketDisconnect`.

### Changed (API)
- Token usage is now derived by a single `astromesh.api.usage.usage_from_trace()`, shared by
  `POST /v1/agents/{name}/run` and the WebSocket handler instead of duplicated. It also no longer
  raises on a malformed span (`{"attributes": None}` previously caused an `AttributeError`).
- The WebSocket no longer emits the stub's `{"type": "response"}` event; a completed run reports
  `{"type": "done", "answer", "session_id", "usage"}`.

### Notes
- `token` carries one whole completion, not individual tokens. Providers implement `stream()` but
  `ModelRouter.route()` only calls `complete()`; wiring real token streaming touches the router the
  whole platform shares and belongs in its own change. The contract survives it: `token` appends, so
  real streaming only subdivides these chunks.
- Under Parallel Fan-Out, subtasks run concurrently via `asyncio.gather`, so their `token` events
  interleave. Sequential patterns concatenate cleanly.
- **This makes the WebSocket endpoint live.** It was a harmless echo; it now runs agents and spends
  on model calls. As with the rest of the API surface, it carries no auth — reachability, rate limiting
  and quotas belong to whoever deploys the runtime.
- Emitting each iteration's `content` exposes the model's per-iteration reasoning to whoever is
  watching. An agent whose run is streamed to end users must be prompted so that `content` is
  narration written for the reader, not private deliberation.

## [v0.33.1] - 2026-07-16

### Fixed (Core)
- **`astromesh.api.main` could not be imported without the optional RAG and SQLite extras**,
  so any slim install — notably the astromesh-os image, whose `.deb` ships only the
  `observability` extra — crashed on startup with `ModuleNotFoundError: No module named
  'numpy'` and could not serve `/v1/health` at all. Two eager module-level imports of
  optional dependencies sat in the boot path: `rag/factory.py` (new in v0.30.0) imports every
  vector store, pulling in `rag/stores/faiss_store.py`'s top-level `import numpy`, and
  `workflow/store.py` imported `aiosqlite` at module level; `api/main.py` imports both the RAG
  and workflow routes. Both now import lazily at call time — matching what these very modules
  already did for `faiss`, and what the chroma/qdrant/pgvector stores do for their SDKs.
  Regression-tested by `tests/test_slim_install.py`, which imports the boot path with the
  optional roots blocked. The bug was invisible to CI, whose dev dependencies pull `numpy` and
  `aiosqlite` in transitively; the astromesh-os boot gate is what caught it.
  (`astromesh/rag/stores/faiss_store.py`, `astromesh/workflow/store.py`)

## [v0.33.0] - 2026-07-16

### Added (Orbit)
- **v0.4.0 — Observability (GCP).** Delivers what the roadmap promised under "v0.2.0" but never
  implemented (that version number was published without its content). `orbit apply` now
  provisions a **Cloud Monitoring dashboard** with Cloud Run's golden signals (on by default),
  and — when `observability.tracing.enabled` is set — an **OpenTelemetry Collector sidecar** that
  receives OTLP on `localhost:4317` and exports to **Cloud Trace**, with the runtime container
  configured to actually emit (`ASTROMESH_OTLP_ENABLED=1`). Two new commands: **`orbit logs`**
  (reads the service's Cloud Run logs from Cloud Logging) and **`orbit upgrade`** (re-renders the
  Terraform templates after a package update and shows a diff). New opt-in `spec.observability`
  config section. There is deliberately no `logging` toggle: Cloud Run ships logs to Cloud Logging
  for free. (`astromesh-orbit`)
- **v0.3.0 — Storage & RAG (GCP).** `orbit apply` now provisions a Cloud Storage bucket
  for RAG source documents (`${project}-<name>-rag-docs`, IAM-wired to the runtime service
  account, exposed to the runtime as `ASTROMESH_RAG_BUCKET`) and an Artifact Registry Docker
  repository (`<name>-images`) for custom images. New opt-in `spec.storage` config section
  (`rag_documents`, `artifact_registry`), both enabled by default. The RAG vector store
  reuses the existing Cloud SQL via pgvector — no separate vector database is provisioned.
  "Cloud CDN for Studio" is dropped from the roadmap (Studio is no longer deployed, per
  6278ccc). (`astromesh-orbit`)

### Added (Docs Site)
- **Interactive zoom/pan/fullscreen for every Mermaid diagram** — each rendered
  `<pre class="mermaid">` now gets a hover-revealed toolbar (zoom out / reset / zoom in /
  fullscreen) plus drag-to-pan, `Ctrl`/`⌘` + wheel zoom-to-cursor, and double-click reset.
  Applied automatically after `mermaid.run()` (no per-page changes), styled to the Mission
  Control theme, and re-applied across Starlight view transitions.
  (`docs-site/src/components/Head.astro`, `docs-site/src/styles/custom.css`)

### Fixed (Observability)
- **The core runtime never wired up OTLP export, and `astromesh-node` duplicated the wiring by
  hand.** `TelemetryManager`, `MetricsManager` and `OTLPCollector` all existed but the core
  `astromesh` package never constructed them — anything embedding or serving the core API
  exported nothing, and there was no env var to turn export on. Separately, `astromesh-node`'s
  daemon already built its own `TelemetryManager`/`OTLPCollector`/`MetricsManager` by hand from
  `runtime.yaml`'s `spec.observability`, gated on that file's `otlp.enabled` flag. Added
  `astromesh/observability/setup.py` (`setup_observability()`), called from
  `AgentRuntime.bootstrap()` before its early returns, which starts the `TelemetryManager`,
  installs an `OTLPCollector` (still backing `GET /v1/traces`) and registers the
  `MetricsManager`. Added the `ASTROMESH_OTLP_ENABLED` env var so containerized deployments can
  enable export. `astromesh-node`'s hand-rolled wiring block is now removed in favor of this
  single path: `AgentRuntime` takes an `observability` dict, and the daemon passes
  `runtime.yaml`'s `spec.observability` through to it, so both the env var and the YAML config
  reach the same wiring instead of racing to install competing collectors and
  `TracerProvider`s. Default behavior is unchanged: with OTLP off, traces stay in the in-memory
  collector and nothing is exported.

### Fixed
- `astromesh-node`'s Centinela CLI (`plan-promotion`, `reconcile`) and its tests read/wrote files
  with `Path.read_text()/write_text()` without an explicit encoding, so on Windows (cp1252/ascii
  locale) they raised `UnicodeError` on PR bodies and locks containing non-ASCII characters
  (em-dash, `·`, emoji). Pinned all file I/O in `commands/centinela.py` and `test_centinela_cli.py`
  to `encoding="utf-8"`, fixing the `test-node (windows-latest)` CI job.
- CI was red because the `centinela` extra (and the `dev` group / `astromesh-node`) declared a
  hard dependency on **astromesh-nebula** via a `path = "../astromesh-nebula"` source. That
  sibling repo is not present on CI runners, so `uv sync` failed to resolve. Removed
  `astromesh-nebula` from the dependency graph in both `pyproject.toml` files (it is a separate,
  unpublished repo — install locally with `uv pip install -e ../astromesh-nebula`), made the
  `from nebula.validation import constrain_label` import in `CentinelaProvider` lazy so the
  provider imports/instantiates without nebula, and guarded the nebula-dependent tests with
  `pytest.importorskip("nebula")` so they skip cleanly when it is absent.

### Changed
- The `centinela` optional extra no longer bundles `astromesh-nebula` (it now installs only
  `huggingface_hub`). Centinela's label-contract enforcement requires nebula installed
  separately; without it the provider still loads but `classify()` raises on first use.

## [v0.32.0] - 2026-07-13

### Added
- **Registración dinámica de blueprints** — `POST /v1/workflows/register` acepta un blueprint
  completo `{workflow, agents, rag_pipelines}` (objetos astromesh) y lo registra en runtime,
  para poder lanzarlo con el `POST /{name}/run` existente sin que estuviera en disco al
  bootstrap. Registra en orden RAG → agentes (`register_agent` + `deploy_agent`) → workflow,
  de modo que el KB de un agente resuelva al construirlo. Idempotente (upsert); `422` en spec
  inválido, `503` sin engine/runtime. Primitivas nuevas: `WorkflowEngine.register_workflow(spec)`
  y `AgentRuntime.register_rag_pipeline(raw)` (agrega al store del runtime `_rag_specs`, el que
  usa `_resolve_rag`). (`astromesh/api/routes/workflows.py`, `astromesh/workflow/__init__.py`,
  `astromesh/runtime/engine.py`)

### Changed
- **`mark_orphaned_failed` gana un guard de staleness opcional** — `mark_orphaned_failed(now=None,
  orphan_after_seconds=0)`: con el default (0) marca TODOS los runs `running` como huérfanos
  (correcto en bootstrap); con `>0` solo marca los que no tienen progreso reciente (`updated_at`
  más viejo que `now - orphan_after_seconds`, o ausente), para que sea seguro de llamar
  periódicamente sin matar un run activo. (`astromesh/workflow/__init__.py`)

## [v0.31.0] - 2026-07-12

> Accumulated release off `develop` since 0.30.0. Beyond the itemized entries below, this
> release also carries the **Centinela** sub-projects merged into `develop` (promotion bot,
> live endpoint provisioning, model-card generator) — see `git log v0.30.0..v0.31.0` for the
> full range.

### Added
- **PgRunStore** — durable `WorkflowRunStore` backed by Postgres via asyncpg, mirroring `SqliteRunStore` column-for-column (upsert via `ON CONFLICT (run_id) DO UPDATE`, a `status` index for `list_by_status`/sweeps). Lives in a separate module so `asyncpg` stays an optional `postgres` extra (`astromesh/workflow/store_pg.py`).
- **Durable HITL workflow engine** (accumulated on `develop` since 0.30.0): `StepType.APPROVAL` human-approval gate plus WAIT/SUSPENDED durable suspend/resume — a pending-approval queue with approve/reject REST (record-only: the approver is declarative, not authenticated), optional `on_reject` routing, timeout auto-reject via the sweep, and orphaned-run recovery (`astromesh/workflow/`, `astromesh/api/routes/workflows.py`).
- RAGPipeline resource CRUD REST API (`/v1/rag/pipelines`): list/get/create/update/delete, in-memory store seeded from `config/rag/*.rag.yaml`, validated via `RAGPipelineLoader.spec_from_raw`. Enables external tools (e.g. Cortex) to author RAGPipeline resources the way `/v1/agents` authors agents. Distinct from the existing `/v1/rag/ingest` and `/v1/rag/query` operation endpoints (`astromesh/api/routes/rag_resources.py`). `spec_from_raw` type-checks every structural node (metadata, spec, each spec section) so a malformed-but-plausible body returns 422 and is never stored — one bad document can't 500 the list endpoint. PUT rejects a `metadata.name` that differs from the URL path (400) so the resource identity stays consistent.

## [v0.29.0] - 2026-07-10

### Added (Backend)
- LiteLLM-backed provider for 100+ cloud models (optional `litellm` extra).
- Source-aware candidate provider builder (`source: litellm|ollama|openai_compat|...`) with graceful skip when an optional provider dep is absent.
- Per-role model routing: agents build one `ModelRouter` per role; `model_fn(role=...)` selects it, undefined roles fall back to `default`; legacy `primary/fallback/extra` normalized into `default`.
- Orchestration patterns request per-role models: ReAct→`reasoner`; PlanAndExecute/ParallelFanOut→`planner`/`worker`/`synthesizer`; Pipeline→`stage:<name>`; Supervisor→`supervisor`; Swarm→`reasoner`.
- Example agent `config/agents/role-router-demo.agent.yaml` demonstrating per-role models across sources (strong `planner` via LiteLLM, cheap `worker`/`default` via Ollama).

### Changed
- Model providers are now declared as per-role `candidates` (positional). The previous reserved-name collision check for `model.extra.primary`/`fallback` no longer applies; legacy `primary/fallback/extra` keys continue to work (normalized into the `default` role).

### Fixed
- A model role whose candidates all fail to register (e.g. a `litellm`-only role without the `litellm` extra installed) now falls back to the `default` role instead of erroring; `/v1/system/doctor` health-checks providers across all roles (previously deduped by slot name across roles).

### CI / Tooling
- CI now runs on pushes to `develop` (previously only `main` and PRs) and enforces both `ruff check` and `ruff format --check` on `astromesh/` **and** `tests/` (previously lint-only, `astromesh/`-only). Cleared the pre-existing lint/format debt in `tests/` in the same pass.
- Added a pinned `.pre-commit-config.yaml` (ruff check + ruff format, scoped to `astromesh/` and `tests/`) and the `pre-commit` dev dependency; run `uv run pre-commit install` to enable the hooks locally.
- Bumped deprecated GitHub Actions off Node.js 20 across all workflows: `actions/checkout` v4→v7, `actions/setup-python` v5→v6, and `astral-sh/setup-uv` v3→v7 (v8 publishes no moving major tag). Disabled setup-uv's default caching to avoid cache-reserve warnings on matrix jobs.

### Documentation
- Provider docs: documented the **Moonshot / Kimi** model family on the Provider Configuration page — `openai_compat` setup against the Moonshot endpoint, thinking-model `reasoning_content` handling across tool-call turns, a per-model **Model Pricing & Cost Estimation** table (incl. `kimi-k2.5` / `kimi-k2.6` and cached-input rates), the **cache-aware pricing** formula that discounts `cached_tokens` and surfaces `cache_read_input_tokens`, and the model-derived **provider label** table (`kimi` / `anthropic` / `openai` / `openai_compat`) used in cost reports and metrics (`docs-site/src/content/docs/configuration/providers.md`)
- Documentation site: added dedicated sections for four previously-undocumented ecosystem projects — **Cortex** (desktop IDE & control plane), **Nexus** (multi-tenant Kubernetes control plane), **Astromesh OS** (immutable `mkosi` appliance), and **Leia** (natural-language Claude Code plugin) — 4 pages each, plus accent-themed `ProductShowcase` landing components (`docs-site/src/content/docs/{cortex,nexus,os,leia}/`, `docs-site/src/components/{Product,Cortex,Nexus,Os,Leia}Showcase.astro`)
- Rewrote the Ecosystem page (6 → 10 components) with a **Forge vs Cortex** comparison clarifying the two coexist (Forge = node-embedded web SPA, Cortex = desktop IDE), and added a note clarifying that **Astromesh Node** is a native OS-service deployment, not a container (`docs-site/src/content/docs/getting-started/ecosystem.md`, `node/introduction.mdx`)
- Repurposed the legacy `deployment/astromesh-os` redirect to point at the new Astromesh OS section, and refreshed component versions across the site (core 0.28.5, ADK 0.1.8, CLI 0.1.1, Node 0.1.1, Orbit 0.2.0, Forge 0.23.0, Cortex 0.12.0, Nexus 0.3.0, Leia 0.1.0, OS phase 2b); registered all new sections in the sidebar (`docs-site/astro.config.mjs`)
- Documentation site is now dark-only by design: overrode Starlight's `ThemeProvider` to force `data-theme="dark"` before paint (removing the system-preference / stored-theme fallback to light) alongside the already-hidden theme toggle (`docs-site/src/components/ThemeProvider.astro`, `custom.css`)

## [v0.28.9] - 2026-07-01

### Added
- Cache-aware pricing for Moonshot/Kimi's context cache. `OpenAICompatProvider.estimated_cost()` now takes an optional `cached_tokens` argument and splits input cost — cached tokens are billed at the model's cached-input rate (`CACHE_INPUT_PRICING`: `kimi-k2.5` $0.0001/1K, `kimi-k2.6` $0.00016/1K), uncached tokens at the normal input rate, output at the full rate. `cached` is clamped to `[0, input_tokens]`, and a model with no cache-price entry falls back to its input rate (no discount, no double-count). `complete()` reads `cached_tokens` from the response `usage` and surfaces it on the response as `usage["cache_read_input_tokens"]` (`astromesh/providers/openai_compat.py`)

## [v0.28.8] - 2026-07-01

### Added
- Kimi pricing + model-derived provider label. Added Moonshot/Kimi cache-miss rates to the `PRICING` table (`kimi-k2.5` $0.0006/$0.0025 per 1K, `kimi-k2.6` $0.00095/$0.0040 per 1K). Introduced `_provider_label(model)` so the shared `openai_compat` adapter attributes traffic correctly: models starting with `kimi`/`moonshot` → `kimi`, `claude` → `anthropic`, `gpt`/`o1`/`o3`/`o4`/`chatgpt` → `openai`, else `openai_compat`. `CompletionResponse.provider` now uses this label instead of the hardcoded `"openai_compat"`, so `by_provider` cost breakdowns and the Prometheus `provider` label separate Kimi from OpenAI (`astromesh/providers/openai_compat.py`)

## [v0.28.7] - 2026-06-16

### Added
- Fase 4 observability runtime: activate OTLP trace export at node startup
  (`set_collector(OTLPCollector)`), emit engine spans from `engine.run`, and a
  `MetricsManager` exporting per-agent egress bytes plus the full engine metric
  set over OTLP. Bundles the `observability` extra (OpenTelemetry SDK + OTLP) in
  the node `.deb` venv. Previously lived only on `develop` and shipped in no
  release; merged onto `main` on top of v0.28.6.

## [v0.28.6] - 2026-06-09

### Fixed
- `ReActPattern` now preserves `reasoning_content` across tool-call turns. Thinking models (e.g. Kimi k2.5/k2.6 on Moonshot) return a `reasoning_content` field alongside `tool_calls` and **require** it to be echoed back on the assistant tool-call message in the next turn, or the API rejects the request with `400 Bad Request` — `thinking is enabled but reasoning_content is missing in assistant tool call message`. The loop previously dropped it, breaking every multi-turn tool call against a thinking model. `CompletionResponse` gained a `reasoning_content` field, `OpenAICompatProvider.complete()` captures it from the response, and `ReActPattern` echoes it back when present (omitted for non-thinking models, so their behavior is unchanged) (`astromesh/providers/base.py`, `astromesh/providers/openai_compat.py`, `astromesh/orchestration/patterns.py`)

## [v0.28.5] - 2026-05-22

### Fixed
- `ReActPattern.execute` now reshapes the normalized internal tool-call `{id, name, arguments:dict}` back to the OpenAI nested shape `{id, type:"function", function:{name, arguments:<JSON string>}}` before echoing it into the next assistant message. After 0.28.4's normalize, the internal shape was being sent over the wire as-is and the API rejected the second turn with `400 Bad Request` whenever an agent took a follow-up step after a tool call. Other patterns (PlanAndExecute, Pipeline, ParallelFanOut) don't echo `tool_calls` back, so they were unaffected (`astromesh/orchestration/patterns.py`)

## [v0.28.4] - 2026-05-22

### Fixed
- `OpenAICompatProvider.complete()` now normalizes tool-calls from the OpenAI nested shape (`{function: {name, arguments-as-json-string}}`) to the flat canonical shape (`{id, name, arguments-as-dict}`) that the orchestration patterns and structured-output consumers expect. Previously a tool-calling agent crashed the run with `KeyError: 'name'` at `orchestration/patterns.py` (`astromesh/providers/openai_compat.py`)

## [v0.28.3] - 2026-05-22

### Fixed
- `OpenAICompatProvider` now fails fast with a clear `ModelProviderError` (`code=model_missing_api_key`) when no API key is configured. Previously it built an empty `Authorization: Bearer ` header and the request died with the cryptic `httpx.LocalProtocolError: Illegal header value b'Bearer '`; the router surfaced that as the last-error string with no hint that a key was simply missing. The error now reads `No API key for OpenAI-compatible provider (model '...')` and names the expected env var. Router fallback is unaffected — the provider raises at request time like any other failure (`astromesh/providers/openai_compat.py`)

## [v0.28.2] - 2026-05-20

No changes to the `astromesh` core package; this release tracks the
subpackage releases below so Docker images (`fulfarodev/astromesh:0.28.2`)
and PyPI builds advance in lockstep with the latest subpackage tags.

### Subpackage releases
- `astromesh-adk` v0.1.7 — `ADKRuntime` rewrite that bridges ADK abstractions to the core engine (orchestration patterns + `ModelRouter` + providers + tracing) and `resolve_provider` `base_url`/`api_key_env` fix so non-OpenAI endpoints are honored. See `astromesh-adk/CHANGELOG.md`.
- `astromesh-orbit` v0.2.0 — custom env vars in Cloud Run, public-by-default services, dual auth (service account + gcloud CLI), auto VPC peering, lock-free ops, `TOFU_PATH` support, plus Cloud Run `PORT`/port-8000/Windows cp1252 fixes. See `astromesh-orbit/CHANGELOG.md`.

## [v0.28.1] - 2026-04-22

### Fixed
- Docker build: copy `config/` into the builder stage before `uv pip install ".[${ASTROMESH_EXTRAS}]"` so hatchling's new `force-include` of `config/ → astromesh/_bundled/config` can resolve; without this, the v0.28.0 wheel-bundling change aborted the release Docker workflow with exit code 1 (`Dockerfile`)

## [v0.28.0] - 2026-04-22

### Added
- `spec.model.extra` — optional map `{name: provider_block}` on agent YAML to register N additional LLM providers alongside `primary` / `fallback`; all registered providers are ranked together by the configured routing strategy. Reserved slot names (`primary`, `fallback`) inside `extra` are rejected to prevent silent shadowing (`astromesh/runtime/engine.py`)
- Test coverage for the extra-provider slot, including the mixed-scenario case (primary + fallback + multiple extras) and the extras-only case with no primary (`tests/test_engine.py`)
- Wheel-friendly config resolution: API now discovers agent/template configs from `astromesh/_bundled/config` when installed from a wheel, or from `<repo>/config` when running from source — no manual `ASTROMESH_CONFIG_DIR` required (`astromesh/api/main.py`, `astromesh/api/routes/templates.py`)
- Hatchling build config force-includes `config/` into the wheel under `astromesh/_bundled/config`, so `pip install astromesh` ships working defaults (`pyproject.toml`)

### Changed
- Default Ollama endpoint in shipped templates and RAG configs normalized to `http://localhost:11434` (previously `http://ollama:11434`, which only resolved inside the Docker Compose network) — makes out-of-the-box `uv run` work without Docker (`config/providers.yaml`, `config/rag/product-knowledge.rag.yaml`, all `config/templates/*.template.yaml`)

## [v0.27.0] - 2026-04-07

### Added
- `WebhookEventDispatcher` — classifies Meta webhook events by `change["field"]` before any parsing; extensible via `WebhookEventHandler` protocol (`astromesh/channels/webhook_dispatcher.py`)
- `StatusUpdateHandler` — built-in handler for WhatsApp delivery/read/failed receipts; emits a `system` SSE event per status update, never routes to the agent
- `DefaultWebhookEventHandler` — fallback for unregistered webhook fields; logs the event and emits a `system` SSE event
- `contact_name: str | None` field on `ChannelMessage` — populated from the Meta `contacts[]` array when available
- `"system"` direction literal on `ChannelEvent` — used for status updates and non-message webhook events surfaced in the Channel Activity panel
- Two-phase dispatch in the per-agent webhook endpoint (`/v1/agents/{name}/channels/whatsapp/webhook`): inspects `change["field"]` before any parsing; user messages are enriched with the sender's WhatsApp display name and routed to the agent; status receipts go to `StatusUpdateHandler`; all other fields go to `WebhookEventDispatcher`
- Contact name passed to `runtime.run()` as `context={"contact_name": ...}` — reference in agent system prompts via `{% if contact_name %}Address the user as {{ contact_name }}.{% endif %}`
- Webhook Event Dispatcher reference documentation with full Meta fields table, custom handler registration guide, and cross-link from the WhatsApp integration guide

### Changed
- `WhatsAppClient.parse_incoming` now accepts a `change["value"]` dict directly instead of the full Meta webhook payload — callers are responsible for iterating `entry[].changes[]` and passing each value

### Fixed
- Per-agent webhook endpoint returns HTTP 400 for non-JSON request bodies (previously returned unhandled 500)
- Channel-level WhatsApp webhook route (`/v1/channels/whatsapp/webhook`) was passing the full Meta payload to `parse_incoming` instead of iterating `entry[].changes[]` — now correctly extracts each `change["value"]`

## [v0.26.0] - 2026-04-07

### Added

- **ChannelEventBus**: thread-safe asyncio event bus (`astromesh/channels/event_bus.py`) that fans out `ChannelEvent` objects to SSE subscribers; ring buffer retains last 100 events for late-joining clients
- **SSE channel events endpoint**: `GET /v1/channels/events?agent=` streams channel traffic as `text/event-stream`; replays buffered events on connect, then streams live; 15 s keepalive pings
- **Incoming event emission**: `receive_agent_message` emits a `direction="in"` `ChannelEvent` for each parsed inbound message before dispatching to the agent
- **Outgoing event emission**: `_process_agent_message` emits a `direction="out"` `ChannelEvent` after a successful `send_text` reply

### Fixed

- **`adapter` unbound in error handler**: added `adapter = None` sentinel before the `try:` block in `_process_agent_message` — prevents `UnboundLocalError` when the adapter was never initialised before an exception
- **Atomic buffer append in EventBus**: moved `self._buffer.append(event)` inside the `self._lock` block to eliminate a race between the buffer write and subscriber fan-out

## [v0.25.0] - 2026-04-07

### Added

- **Per-agent channel webhooks**: new endpoints `GET/POST /v1/agents/{agent_name}/channels/{channel_type}/webhook` — each agent gets its own webhook URL with its own credentials, enabling multi-agent multi-channel deployments from a single runtime
- **Channel config resolver**: `astromesh/channels/resolver.py` — resolves `${ENV_VAR}` references in agent channel config, creates cached adapter instances per agent
- **Agent YAML channels spec**: agents can now declare `channels:` in their spec with per-channel config (tokens, secrets), replacing the global `channels.yaml` default_agent pattern

### Changed

- **Backward compatible**: existing global `/v1/channels/whatsapp/webhook` route stays as deprecated fallback

## [v0.24.0] - 2026-04-06

### Added

- **orbit**: Custom environment variables in Cloud Run — `OrbitSpec.env` dict rendered as additional env blocks in the Cloud Run template. Cortex injects workspace environment variables during provision
- **orbit**: Cloud Run services are now public by default (allUsers IAM binding) — enables Cortex browser to call runtime API without IAM tokens
- **orbit**: `OrbitMetadata.environment` now accepts `develop | staging | production` (was `dev`)

### Subpackage releases

- `astromesh-orbit` v0.2.0 — custom env vars, public Cloud Run, develop environment

## [v0.23.9] - 2026-04-06

### Fixed

- **api**: Default `ASTROMESH_CORS_ORIGINS` to `*` (was `http://localhost:5173`) — enables Cortex (Electron) to call the runtime API on Cloud Run deployments without CORS errors
- **orbit**: Removed reserved `PORT` env var from Cloud Run template — Cloud Run sets it automatically from the `ports` block

### Subpackage releases

- `astromesh-orbit` v0.1.10 — Cloud Run template PORT fix

## [v0.23.8] - 2026-04-06

### Fixed

- **orbit**: Set Cloud Run container port to 8000 (matching astromesh runtime's uvicorn default) with `ports` block and `PORT` env var in Cloud Run template

### Subpackage releases

- `astromesh-orbit` v0.1.9 — Cloud Run port 8000 fix

## [v0.23.7] - 2026-04-06

### Added

- **orbit**: Auto-create VPC peering for Cloud SQL during provision — `ensure_vpc_peering()` creates IP range + private services connection via google-auth API when `GOOGLE_APPLICATION_CREDENTIALS` is set
- **orbit**: `-lock=false` on all tofu commands (init, plan, apply, destroy) to prevent stale state lock conflicts in single-user Cortex deployments
- **orbit**: `-reconfigure` flag on `tofu init` to handle backend config changes without interactive prompts

### Fixed

- **orbit**: VPC access connector name truncated to 19 chars + "-vpc" suffix to meet GCP's 23-char limit

### Subpackage releases

- `astromesh-orbit` v0.1.8 — auto VPC peering, lock-free operations, init reconfigure

## [v0.23.6] - 2026-04-06

### Fixed

- **orbit**: `ensure_gcs_state_bucket` now uses `google-cloud-storage` Python library when `GOOGLE_APPLICATION_CREDENTIALS` is set, removing the hard dependency on `gsutil` CLI. Falls back to gsutil when no service account key is present. Handles `FileNotFoundError` gracefully when neither is available

### Changed

- **orbit**: Added `google-cloud-storage>=2.14` to `[gcp]` optional dependencies

### Subpackage releases

- `astromesh-orbit` v0.1.7 — GCS state bucket via Python API (no gsutil needed)

## [v0.23.5] - 2026-04-06

### Added

- **orbit**: `TerraformRunner` reads `TOFU_PATH` env var to locate the OpenTofu/Terraform binary, with fallback chain: `TOFU_PATH` -> `tofu` in PATH -> `terraform` in PATH. Enables Cortex to bundle OpenTofu without requiring system-wide install

### Subpackage releases

- `astromesh-orbit` v0.1.6 — `TOFU_PATH` env var support in TerraformRunner

## [v0.23.4] - 2026-04-06

### Fixed

- **orbit**: Replace Unicode symbols (✓, ✗, →, —) with ASCII equivalents in CLI output — fixes `UnicodeEncodeError` on Windows cp1252 consoles and Electron subprocess pipes

### Subpackage releases

- `astromesh-orbit` v0.1.5 — Windows-safe ASCII CLI output

## [v0.23.3] - 2026-04-06

### Added

- **orbit**: Dual-auth support in GCP validators — when `GOOGLE_APPLICATION_CREDENTIALS` is set, validators use `google-auth` + `google-cloud-resource-manager` libraries instead of requiring gcloud CLI. Auth, project, and API checks all auto-select the appropriate method

### Subpackage releases

- `astromesh-orbit` v0.1.4 — service account auth support in validators

## [v0.23.2] - 2026-04-06

### Fixed

- **orbit**: Handle missing gcloud CLI gracefully — `_run_gcloud` now catches `FileNotFoundError` and returns error code 127 instead of crashing with an unhandled exception when gcloud is not installed

### Subpackage releases

- `astromesh-orbit` v0.1.3 — graceful handling of missing gcloud CLI

## [v0.23.1] - 2026-04-06

### Fixed

- **orbit**: Use `gcloud.cmd` on Windows for `asyncio.create_subprocess_exec` — fixes `FileNotFoundError` when running `astromeshctl orbit plan/apply` on Windows

### Changed

- **docs**: Updated Ecosystem table with current versions — Core v0.23.1, CLI v0.1.1, Orbit v0.1.2; added Cortex v0.3.0 and Nexus v0.3.0 as new ecosystem components

### Subpackage releases

- `astromesh-orbit` v0.1.2 — Windows `gcloud.cmd` fix

## [v0.23.0] - 2026-03-30

**Subpackage releases:** core v0.23.0 | forge v0.23.0

### Added (Backend)

- **Trace query capture** — root `agent.run` spans now store the user query (up to 5k chars) as a `query` attribute
- **Trace input messages** — `llm.complete` spans now capture user-role messages as `input_messages` attribute for full trace visibility

### Added (Astromesh Forge)

- **Span input tab redesign** — input tab now shows User Query, Input Messages, and System Prompt as labeled sections with color-coded headers
- **Overview query preview** — span overview tab displays user query and input message previews with "View full input" links for long content
- **Input tab detection** — span detail panel now correctly enables the Input tab when `query` or `input_messages` attributes are present

## [v0.22.0] - 2026-03-30

**Subpackage releases:** core v0.22.0 | forge v0.22.0

### Added (Backend)

- **`psutil` dependency** — added `psutil>=5.9.0` to core dependencies for system resource monitoring
- **Example agent configs** — added `autolink-parts` (automotive parts advisor) and `chef-iberia` (Iberia chef assistant) agent YAML definitions
- **Config package** — added `astromesh/config/agents/` for bundled agent configurations

### Changed

- **Docs site dark-only theme** — removed light theme CSS fallback (`[data-theme='light']` block); consolidated `:root` declarations into a single dark-mode-only block

## [v0.21.0] - 2026-03-22

**Subpackage releases:** core v0.21.0 | forge v0.21.0

### Added (Backend)

- **Span enrichment** — `llm.complete` spans now capture model name, provider, latency (ms), estimated cost, rendered prompt (truncated at 10k chars), model response (truncated at 10k chars), and normalized tool calls
- **Tool span enrichment** — `tool.call` spans now capture tool arguments and execution result (truncated at 5k chars)
- **Orchestration step events** — `orchestration` span records each ReAct/PlanAndExecute step as a timestamped event with thought, action, action_input, observation, and result fields
- **Error capture** — all span error paths (`llm.complete`, `tool.call`, `agent.run`) now record `error_message` attribute
- **Helper functions** — `_truncate()` for safe text truncation, `_normalize_tool_calls()` for provider-agnostic tool call format, `_parse_args()` for JSON string argument handling (OpenAI compatibility)
- **Agent YAML persistence** — agents created or updated via the HTTP API (`POST /v1/agents`) are written to `agents/<name>.agent.yaml` under `ASTROMESH_CONFIG_DIR` when `ASTROMESH_PERSIST_AGENTS=1` (default). Set to `0` for tests.
- **Multi-root template discovery** — `GET /v1/templates` now merges `*.template.yaml` from multiple directories: bundled package templates, `${ASTROMESH_CONFIG_DIR}/templates`, `./config/templates`, and `ASTROMESH_TEMPLATES_DIR`. Later sources override earlier when names match. Empty directories no longer hide built-in templates.
- **Lifespan runtime wiring** — when runtime is pre-injected (e.g. by `astromeshd`), lifespan now wires all route modules (system, memory, whatsapp) instead of only agents

### Changed (Backend)

- **Node daemon template guard** — `astromeshd` skips `set_templates_dir` when `templates/` exists but contains no `*.template.yaml` files
- **Lifespan cleanup** — removed lifespan-level template directory management; templates route handles its own directory resolution

### Added (Astromesh Forge)

- **Span Detail Panel** — split-panel trace inspector with 7 tabbed views for deep debugging:
  - **Overview** tab: model/provider/latency/cost metrics grid, token usage (input/output/total), orchestration step visualization (thought → action → observation chain with colored borders), response preview, and error display
  - **Input** tab: full rendered prompt sent to the LLM
  - **Output** tab: full model response or tool execution result
  - **Tool Calls** tab: normalized tool call arguments and results as formatted JSON
  - **Guardrails** tab: guardrail events with action type coloring (ready for when guardrail execution is wired)
  - **Events** tab: chronological span events with relative timestamps
  - **Raw** tab: full JSON dump of span attributes and events with copy-to-clipboard
- **Chip indicators** — inline emoji badges on each span row indicating available data (💬 response, 🔧 tool calls, ✅ success, 📋 events, ⚠️ error, 🛡️ guardrails); clicking a chip opens the detail panel on the corresponding tab
- **Typed span attributes** — `SpanAttributes` interface replacing untyped `Record<string, unknown>` for type-safe attribute access
- **Popout detail panel** — maximize button opens span detail as a separate resizable panel between center and right panels; timeline stays visible for navigation; Esc to close; selecting a different span updates the popout automatically
- **Agent edit shortcuts** — Wizard and Canvas edit buttons in agent selector for quick navigation to `/wizard/{name}` and `/canvas/{name}`

### Changed (Astromesh Forge)

- **Resizable right panel** — panel width now adjustable via horizontal drag handle on left edge (280–900px range, persisted in localStorage); double-click handle to reset to default (420px)
- **Resizable popout panel** — popout detail panel width adjustable (320–1000px), also persisted in localStorage
- **Resizable vertical split** — timeline and detail panel heights adjustable via drag handle; detail panel only appears when a span is selected
- **Detail panel full height** — Input, Output, and Raw tabs now fill all available vertical space instead of being capped at 400px
- **Duration formatting** — span durations now display as human-readable values (`17.5s` instead of `17493.289947509766ms`)
- **Span selection** — clicking a span highlights it and loads its detail below; chevron click expands/collapses children independently of selection

### Fixed (Astromesh Forge)

- **Flat attribute reads** — `TraceTimeline` and `SpanNode` now read `input_tokens`/`output_tokens` directly from span attributes instead of broken nested `metadata.usage.prompt_tokens` path
- **Horizontal resize drag** — fixed closure capturing null element on mount; drag now uses `window.innerWidth - e.clientX` directly
- **Forge integration test** — template assertion now checks name membership instead of exact count, compatible with multi-root discovery
- **Test isolation** — `conftest.py` auto-disables agent YAML persistence (`ASTROMESH_PERSIST_AGENTS=0`) to prevent writing into repo during tests

## [v0.20.0] - 2026-03-21

**Subpackage releases:** core v0.20.0 | forge v0.20.0 | orbit v0.1.1 | adk v0.1.6 | cli v0.1.1 | node v0.1.1

### Added (Astromesh Forge)

- **Developer Console** (`/console`) — full-page playground for live agent testing and debugging
  - Three-column layout: agent config overrides (left), interactive chat (center), trace timeline (right)
  - Parameter overrides: change model, temperature, max_tokens, and toggle tools on/off without editing agent config
  - Trace timeline: hierarchical span tree (agent.run → memory_build → prompt_render → llm.complete → tool.call → memory_persist) with expandable details showing prompts, LLM responses, tool arguments/results, and token usage
  - Run history: clickable list of past runs in the current session
  - Compare mode: select two runs for side-by-side trace comparison with diff highlighting
  - Inline tool usage badges on assistant messages showing tool name and latency
  - Token/cost summary bar per run (tokens in/out, model, duration)
- **Canvas pipeline editing** — drag-and-drop pipeline blocks in micro-view
  - PipelinePropertiesPanel for editing block config within the canvas
  - `nodesToAgent` utility for canvas → AgentConfig roundtrip conversion
  - Pipeline graph utilities: append, remove, reconnect, and reposition nodes
  - Pipeline presets for common agent patterns
- **Lucide React icon library** — added `lucide-react` for consistent iconography across the UI
- **Toast notification system** — non-blocking toast notifications (success/error/info/warning) replacing browser `alert()` calls
- **Reusable UI primitives** — `Skeleton` (loading states), `EmptyState` (empty data views), `Tooltip` (hover hints)

### Changed (Astromesh Forge)

- **Header navigation** — icons on all nav links (Dashboard, Templates, Console), active route highlighting, Hexagon logo icon, Wifi/WifiOff/Loader2 connection status replacing colored dot
- **Dashboard** — QuickActions cards use proper icons (PlusCircle, LayoutTemplate, FileUp) replacing Unicode characters; AgentList shows Bot icons, status badge icons (FileEdit/CheckCircle2/PauseCircle), action button icons (Pencil/Rocket/Pause/Trash2), loading skeleton, and EmptyState for no agents/disconnected
- **Wizard step indicator** — step-specific icons (User, Cpu, Wrench, GitBranch, Settings, MessageSquare, ClipboardCheck) replacing step numbers; Check icon for completed steps
- **Console panels** — section header icons throughout (Bot, SlidersHorizontal, Terminal, Activity, History), Send icon button, Eraser/RotateCcw button icons, span type icons (Bot/Brain/Wrench/Shield/Database), ChevronDown/ChevronRight for expand/collapse
- **Compare mode redesign** — full-width layout replacing cramped 340px side panel; summary stat cards (duration/tokens/spans with delta percentages); span-by-span matched comparison with dual duration bars; inline run picker dropdowns to switch runs without exiting compare
- **Run summary bar** — now shows cumulative totals across all runs in the session instead of only the active run
- **Chat bubbles** — token usage (in/out) displayed on each assistant message
- **Canvas toolbox** — section icons (Wrench/Link2/Database/Shield/Cpu/Bot), ChevronUp/ChevronDown replacing Unicode arrows, Loader2 spinner for loading states
- **Templates gallery** — Search icon in search input, Skeleton card grid for loading, EmptyState for no results
- **Deploy modal** — ChevronRight icon replacing Unicode play triangle, Rocket icon on deploy button
- **Modal component** — X icon replacing Unicode `✕` close button
- **Button component** — optional `icon`/`iconRight` props for rendering Lucide icons
- **Badge component** — optional `icon` prop for rendering Lucide icons
- **Agent list Canvas button** — direct link to `/canvas/{name}` pipeline editor from the dashboard agent table

### Added (Backend)

- ASGI lifespan context manager (`astromesh/api/main.py`) — bootstraps AgentRuntime and wires all route modules automatically when running via `uvicorn`
- Template auto-discovery — `templates.py` resolves `config/templates/` via `ASTROMESH_TEMPLATES_DIR` env var, cwd, or package anchor without requiring explicit `set_templates_dir()` calls
- `AgentRunResponse.trace` field — run endpoint now returns full distributed trace data (previously computed but discarded)
- LLM provider auto-registration — `AgentRuntime._register_model_providers()` wires Ollama and OpenAI-compatible providers from agent YAML model spec
- Structured error types — `ModelProviderError` with typed payloads and 502 HTTP mapping in agent run endpoint
- Structured logging — `logging_config` module and debug logging in agent run endpoint (start/done with metrics)
- Model router improvements — better provider selection and error handling

### Fixed

- AgentRuntime skips agents that fail to build instead of crashing the entire bootstrap
- Forge wizard `StepIdentity` no longer crashes when identity fields are partially defined (e.g. from templates)
- `astromesh-copilot.agent.yaml` references updated to match available builtin tools (`json_transform`, `text_summarize` replacing removed `validate_yaml`, `list_builtin_tools`)
- Astromesh Node daemon gracefully handles missing dependencies
- Agent configs (sales-qualifier, support-agent, whatsapp-assistant) updated from Docker service name `ollama:11434` to `localhost:11434` for local development
- **Token usage extraction** — backend now correctly reads `input_tokens`/`output_tokens` from `span.attributes` (runtime format) in addition to legacy `span.attributes.metadata.usage` path
- **Compare mode button** — fixed `setCompare` always passing `null` in both branches of the ternary (never entering compare mode)

### Removed

- **`astromesh-cloud/`** — removed legacy cloud multi-tenant layer (API + Studio frontend). Auth, org management, BYOK, usage tracking, and execution proxy functionality will be absorbed by a future project
- **Cloud API and Studio from Orbit** — removed `cloud_api` and `studio` compute services, container images, and database from Orbit config, GCP provider, Terraform templates, wizard presets, and tests
- **Cloud documentation** — removed all 6 cloud docs pages
- **Nexus deploy target** — removed from Forge deployment docs

### Changed (Orbit)

- Deployment costs reduced: Starter ~$30 → **~$15/mo**, Pro ~$150 → **~$80/mo** (only runtime deployed)

### Changed (Tests)

- Test suite uses `asgi-lifespan` `LifespanManager` for proper runtime initialization
- Tests updated for draft lifecycle (`register_agent` → draft status in `_agent_configs`)
- Template tests use auto-discovery instead of hardcoded directory paths
- Forge client tests cover `runAgent`, `getTraces`, `getTrace` methods
- Added `nodes-to-agent` roundtrip tests for canvas pipeline editing

---

## [v0.19.3] - 2026-03-20

### Fixed

- Removed stale `test_init.py` from root tests (imported deleted `cli` module)
- Fixed `test_dynamic_agents.py` to match agent lifecycle: `register_agent` stores as draft in `_agent_configs`, not `_agents`
- Fixed `test_installer_windows.py` path comparisons for cross-platform CI

---

## [v0.19.2] - 2026-03-20

### Fixed

- Windows installer tests now use platform-agnostic path comparison (pass on Linux CI)
- CI workflow ignores doc-only changes (`paths-ignore` for docs/, docs-site/, *.md)
- PyPI publish no longer fails on re-publish (`skip-existing: true` for TestPyPI and PyPI)
- All release workflows use strict semver tag patterns (`v[0-9]+.[0-9]+.[0-9]+`)

---

## [v0.19.1] - 2026-03-20

### Changed (Docs-site)

- Replaced Cloud with Forge in ecosystem page (table, diagram, decision matrix, next steps)
- Updated SocialIcons version badges: removed Cloud, added CLI, Node, and Orbit
- Updated README ecosystem table: Cloud → Forge, Core version → v0.19.0
- Increased header logo size from 3.2rem to 4.2rem

---

## [v0.19.0] + [cli-v0.1.0] + [node-v0.1.0] - 2026-03-20

### Added (Astromesh CLI)

- **Astromesh CLI v0.1.0** (`astromesh-cli/`) — extracted from astromesh-node as standalone CLI tool for managing nodes and clusters
  - 14 daemon-client commands (status, doctor, agents, providers, mesh, peers, services, run, ask, traces, metrics, cost, tools, dev)
  - Scaffolding tool (`new`) for agents, workflows, and tools with Jinja2 templates
  - Plugin discovery system (`astromeshctl.plugins` entry points) — Node and Orbit register as plugins
  - HTTP client configurable via `ASTROMESH_DAEMON_URL` env var
  - 23 unit tests

### Added (Astromesh Forge)

- **Astromesh Forge** (`astromesh-forge/`) — visual agent builder SPA (Vite + React + TypeScript)
  - **Dashboard** — agent list with status indicators, quick actions, and search
  - **7-step Wizard** — identity, model, prompts, orchestration, tools, memory, guardrails
  - **Canvas** — macro (agent graph) and micro (pipeline) views with drag-and-drop nodes
  - **Templates gallery** — 15 pre-built agent templates with search, preview, and variable customization
  - **Deploy modal** — local, remote, and Nexus target selection
  - **Zustand stores** — connection, agent editor, and agent list state management
  - **Template engine** — YAML converter and canvas converters
  - **API client** — TypeScript types and HTTP client for Astromesh API
  - **Docs-site section** — 6 pages (introduction, quickstart, wizard guide, canvas guide, templates, deployment)

### Added (Core Runtime)

- **Agent status lifecycle** — draft → deployed → paused state machine with transitions
- **API endpoints** — PUT agent update, POST deploy, POST pause endpoints
- **Templates endpoint** — GET `/v1/templates/` serving 15 pre-built agent templates
- **CORS middleware** — configurable CORS for Forge SPA integration
- **Forge static mount** — serves Forge SPA from `/forge/` path

### Added (Templates)

- **15 pre-built agent templates** for business use cases in `config/templates/`

### Changed (Node)

- **BREAKING**: `astromeshctl` binary removed from astromesh-node — install via `astromesh-cli` package
- Node now registers `init`, `validate`, `config` as a plugin into `astromeshctl`
- Added `astromesh-cli>=0.1.0` as dependency for transition period

### Changed (Docs-site)

- **Ecosystem page** — new `getting-started/ecosystem.md` with component table, relationship diagram, decision matrix, and deployment layers
- **README** — ecosystem summary table with all 6 components, dedicated Node section, project structure updated

---

## [node-v0.1.0] - 2026-03-20

### Added (Astromesh Node)

- **Astromesh Node v0.1.0** (`astromesh-node/`) — cross-platform system installer and daemon, extracted from "Astromesh OS" as a standalone subproject
  - **ServiceManagerProtocol** — runtime-checkable Protocol abstracting init systems across platforms, following the same pattern as `ProviderProtocol`
  - **SystemdManager** (Linux) — `sd_notify` readiness signaling, `systemctl` service management, `SIGHUP` config reload
  - **LaunchdManager** (macOS) — `launchctl` plist management, `SIGHUP` config reload, `/Library/LaunchDaemons` integration
  - **WindowsServiceManager** — `win32serviceutil` / `sc.exe` fallback, Windows Service lifecycle management
  - **ForegroundManager** — no-op adapter for dev mode, Docker containers, and `--foreground` usage
  - **InstallerProtocol** — platform-specific filesystem paths and installation (Linux FHS, macOS `/Library/`, Windows `%ProgramData%`)
  - **Platform-agnostic daemon** (`astromeshd`) — refactored from monorepo `daemon/astromeshd.py` with `--foreground` flag, platform-aware config detection, and no hardcoded paths
  - **CLI migration** — `astromeshctl` (17 commands) moved to subproject with updated imports
  - **Packaging** — `.deb` (Debian/Ubuntu), `.rpm` (RHEL/Fedora), `.tar.gz` (macOS), `.zip` (Windows) build scripts; all artifacts published to GitHub Releases
  - **launchd plist** — `com.astromesh.daemon.plist` for macOS daemon registration
  - **Windows Service wrapper** — `astromeshd-service.py` using `win32serviceutil.ServiceFramework`
  - **`install.ps1`** — Windows installer script (directory creation, PATH setup)
  - **7 profiles** on all platforms — full, gateway, worker, inference, mesh-gateway, mesh-worker, mesh-inference
  - **Doctor migration check** — `astromeshctl doctor` warns about stale `astromesh` deb package on Linux
  - **55 unit tests** covering all platform adapters, installers, daemon config, and argument parsing

### Added (CI/CD)

- **`release-node.yml`** — GitHub Actions workflow triggered by `node-v*` tags; parallel build jobs for Linux (deb/rpm), macOS (tar.gz), Windows (zip); artifacts uploaded to GitHub Release
- **`test-node` CI job** — cross-platform test matrix (ubuntu, macos, windows) in `ci.yml`

### Added (Docs-site)

- **Astromesh Node documentation** — 9 new pages: introduction, quick start, 4 per-platform installation guides (Debian, RHEL, macOS, Windows), configuration, CLI reference, troubleshooting
- **NodeShowcase** — home page component showcasing 4 supported platforms with feature grid
- **Sidebar section** — "Astromesh Node" top-level section in docs navigation

### Changed

- **BREAKING**: Renamed "Astromesh OS" to "Astromesh Node" globally across codebase, docs, and CI
- **BREAKING**: `astromeshd` and `astromeshctl` entry points removed from root `pyproject.toml` — install via `astromesh-node` package
- `deployment/astromesh-os.md` replaced with redirect to `node/introduction`
- Root `pyproject.toml` no longer includes `cli` and `daemon` optional dependencies

### Removed

- `daemon/` directory from monorepo root (moved to `astromesh-node/src/astromesh_node/daemon/`)
- `cli/` directory from monorepo root (moved to `astromesh-node/src/astromesh_node/cli/`)
- `packaging/` directory and `nfpm.yaml` from monorepo root (moved to `astromesh-node/packaging/`)
- `build-deb` job from `release.yml` (replaced by `release-node.yml`)
- `build-deb-test` job from `ci.yml` (replaced by `test-node`)

---

## [v0.18.0] + [orbit-v0.1.0] - 2026-03-18

### Added (Orbit)

- **Astromesh Orbit v0.1.0** (`astromesh-orbit/`) — cloud-native deployment subproject for provisioning the full Astromesh stack on GCP using managed services
  - **Provider plugin architecture** — `OrbitProvider` Protocol (`@runtime_checkable`) with GCP as first implementation; generates Terraform HCL from Jinja2 templates
  - **GCP provider** — Cloud Run (runtime, cloud-api, studio) + Cloud SQL for PostgreSQL + Memorystore for Redis + Secret Manager + VPC Connector + IAM
  - **CLI plugin** — `astromeshctl orbit` with 6 commands: `init` (interactive wizard), `plan`, `apply`, `status`, `destroy`, `eject` (standalone Terraform export)
  - **Wizard presets** — Starter (~$30/mo) and Pro (~$150/mo) with explicit resource values
  - **orbit.yaml** — declarative config (`apiVersion: astromesh/v1, kind: OrbitDeployment`) with Pydantic v2 validation
  - **TerraformRunner** — async subprocess wrapper for terraform CLI
  - **State management** — remote GCS bucket with versioning and collision handling
  - **61 tests** covering config, core types, templates, provider, runner, and wizard

### Changed (CLI)

- **Plugin discovery** — `astromeshctl` now scans `importlib.metadata.entry_points(group="astromeshctl.plugins")` to discover and register external CLI plugins

### Added (Docs-site)

- **Orbit documentation** — 5 MDX pages (introduction, quickstart, configuration, GCP provider, CLI reference) with sidebar section
- **OrbitShowcase** — promotional component on docs-site homepage with feature cards and resource provisioning overview

### Added (Docs)

- **ORBIT_OVERVIEW.md** — architecture, provider plugins, multi-cloud vision, service roadmap
- **ORBIT_QUICKSTART.md** — install, GCP auth, init → plan → apply walkthrough, eject
- **ORBIT_CONFIGURATION.md** — complete orbit.yaml reference with all fields, presets, and validation rules

### Added (Cloud API)

- **Auto-migrate on startup** — `init_db()` creates all tables via `Base.metadata.create_all` during lifespan, removing the need for manual migration steps
- **Dockerfile** — production-ready container image for Cloud API (Python 3.12-slim, port 8001)

### Changed (Cloud API)

- **Dev login endpoint** — accepts JSON body (`DevLoginRequest`) in addition to query params; returns enriched `DevLoginResponse` with `token`, `user`, and `org_slug`; ensures existing users without an org get one created automatically
- **Default API port** — changed from 8000 to 8001 to avoid conflicts with Astromesh core runtime

### Changed (Cloud Studio)

- **API client endpoints** — aligned API key routes (`/api-keys` → `/keys`) and provider key routes to match Cloud API; added typed `ApiKeyRecord`; normalized response field mapping
- **Navigation routes** — simplified sidebar and agent card links by removing `orgSlug` prefix from paths
- **Deploy snippets** — base URL now reads from `NEXT_PUBLIC_API_URL` env var instead of deriving from `window.location`

### Fixed (Cloud Studio)

- **Usage page** — `formatNumber` now handles `null`/`undefined`/`NaN` values; usage data is normalized to handle alternate field names from the API (`total_tokens_in` → `tokens_in`, etc.)

### Added (Docs-site)

- **Astromesh Cloud documentation** — six new MDX pages under `docs-site/cloud/` (introduction, quickstart, studio guide, agent lifecycle, authentication, API reference) plus sidebar section; companion markdown docs in `docs/` (CLOUD_OVERVIEW, CLOUD_QUICKSTART, CLOUD_API_REFERENCE)

### Changed (Docs-site)

- **Hero logo size** — increased splash page logo from 420px to 560px max-width with stronger cyan glow
- **Header logo size** — bumped from 2.4rem to 3.2rem with stronger glow effect

### Fixed (Docs-site)

- **ADK version display** — ADKShowcase now reads version dynamically from `pyproject.toml` instead of a hardcoded string
- **Cloud MDX build** — escaped JSX variables in Cloud MDX files to fix Astro build errors

---

## [adk-v0.1.5] - 2026-03-17

### Fixed (ADK)

- **CLI dependencies** — moved `typer` and `rich` from optional `[cli]` extras to base dependencies; the `astromesh-adk` entry point always requires them
- **Build error** — removed stale `[cli]` reference from `[all]` optional-dependencies group that caused hatchling `ValueError`
- **TestPyPI smoke test** — added retry loop (5 attempts, 30s between) to handle TestPyPI indexing delay

### Changed (ADK)

- **Core dependency floor** — bumped to `astromesh>=0.17.2` to require runtime prerequisites (dynamic agent CRUD, BYOK, usage tracking)

## [v0.17.4] - 2026-03-17

### Fixed (Runtime)

- **Release workflow smoke tests** — added `--prefer-binary --only-binary=:all:` flags to pip install in TestPyPI smoke tests
- **TestPyPI smoke test** — added retry loop (5 attempts, 30s between) to handle TestPyPI indexing delay
- **Core smoke test** — replaced `astromeshctl --help` check with module import verification (`AgentRuntime`, `ModelRouter`); CLI entry point depends on `cli/` module not packaged in pip install
- **Test compatibility** — fixed CLI and daemon integration test imports

### Changed (Docs-site)

- **Header logo size** — increased from 1.6rem to 2.4rem for better visibility
- **Per-product version badges** — header now shows Core, ADK, and Cloud versions with color-coded badges (cyan/purple/green)
- **CI/CD status badges** — added StatusBadges component to homepage with CI, Release, Deploy Docs, Release PyPI, Release ADK workflows; Packages section with PyPI + TestPyPI versions; Info section with version, python, license
- **Badge reorganization** — moved Release PyPI and Release ADK badges from Packages to CI/CD group; added TestPyPI version badges

## [cloud-v0.1.0] - 2026-03-17

### Added (Cloud API)

- **Astromesh Cloud API** (`astromesh-cloud/api/`) — multi-tenant FastAPI service for managed AI agent platform
  - **Authentication** — Google/GitHub OAuth stubs + dev login; JWT access tokens (15 min) + refresh tokens (7 days); auto-creates organization on first login
  - **Organizations** — CRUD with slug-based routing; member management with invite; org limits (5 agents, 1000 req/day, 3 members)
  - **Agent lifecycle** — full state machine: `draft` → `deployed` → `paused`; wizard config stored as JSONB; runtime name namespaced as `{org_slug}--{agent_name}`
  - **Config builder** — translates wizard JSON (tone, model, tools, memory, guardrails, orchestration) into valid Astromesh agent YAML config
  - **Runtime proxy** — httpx client to Astromesh runtime with session ID prefixing (`{org_slug}:{session_id}`), BYOK header injection (`X-Astromesh-Provider-Key/Name`), and agent register/unregister
  - **API key management** — generate `am_` prefixed keys with bcrypt hashing; scoped access (`agent:run`, `agent:manage`); full key shown once on creation
  - **Provider key management** — Fernet-encrypted storage for BYOK keys (OpenAI, Anthropic, etc.); upsert semantics per provider
  - **Usage logging** — per-request token/cost tracking via `UsageLog`; aggregated summary endpoint filterable by period
  - **Rate limiting** — daily request count enforcement via DB query (Redis in v2)
  - **Reconciliation** — on startup, re-registers all `deployed` agents on the runtime if missing
  - **Docker Compose** — local dev setup with Cloud API + PostgreSQL
- **69 tests** covering all endpoints, services, and edge cases

### Added (Cloud Studio)

- **Astromesh Cloud Studio** (`astromesh-cloud/web/`) — Next.js 14 web app for no-code agent design and management
  - **Login page** — dev login flow with auto org creation; Google/GitHub OAuth placeholders
  - **Dashboard layout** — fixed sidebar navigation, auth guard, user header with logout
  - **Agent list** — responsive card grid with status badges (draft/deployed/paused with pulse dot); deploy/pause/delete actions; empty state with CTA
  - **Agent wizard** — 5-step guided flow:
    - Step 1 (Identity): name with auto-slug, system prompt, tone selector (Professional/Casual/Technical/Empathetic)
    - Step 2 (Model): curated cards — Free tier (Llama 3, Mistral, Phi-3) + BYOK (GPT-4o, Claude Sonnet, Gemini); routing strategy selector
    - Step 3 (Tools): 10 available tools with toggles + 12 "Coming Soon" tools with notify intent
    - Step 4 (Settings): memory toggle, PII/content guardrails, orchestration pattern selector with plain language
    - Step 5 (Deploy): YAML preview, inline test chat, deploy with API endpoint + code snippets (curl/Python/JS)
  - **Edit wizard** — loads existing agent config, "Update & Re-deploy" flow
  - **Settings pages** — org name/members management, API key creation with one-time display, provider key management (OpenAI/Anthropic/Google)
  - **Usage dashboard** — summary cards (requests, tokens, cost) with 7d/30d/90d period selector
  - **Astromesh brand palette** — cyan `#00d4ff` accent, dark surfaces, DM Sans + JetBrains Mono fonts
  - **Dockerfile** — multi-stage build with standalone Next.js output

## [v0.17.0] - 2026-03-17

### Added (Runtime)

- **Dynamic agent CRUD** — `register_agent(config)` and `unregister_agent(name)` methods on `AgentRuntime`; upsert semantics for idempotent reconciliation
- **`POST /v1/agents`** — register a new agent dynamically from JSON config (same schema as YAML)
- **`DELETE /v1/agents/{name}`** — remove a dynamically registered agent
- **BYOK provider key override** — `X-Astromesh-Provider-Key` and `X-Astromesh-Provider-Name` headers on `POST /v1/agents/{name}/run`; request-scoped provider override passed to `ModelRouter`; key never persisted
- **Provider factory** (`astromesh/providers/factory.py`) — `create_provider(name, api_key)` for dynamic provider instantiation (used by BYOK flow)
- **Usage in response** — `AgentRunResponse` now includes optional `usage` field (`tokens_in`, `tokens_out`, `model`) extracted from trace spans
- **Memory delete endpoint** — `DELETE /v1/memory/{agent}/history/{session}` now functional (was stub); wired via `set_runtime` pattern

### Added (Docs-site)

- **Header logo** — replaced text title with Astromesh logo image via Starlight `logo.replacesTitle`
- **FeatureCards redesign** — bento-grid layout with 2 hero cards + 4 compact cards; accent top borders, radial gradient hover glow, tag badges
- **DevToolkit redesign** — segmented tab control with equal-width columns; capability cards with accent left borders, numbered indices, terminal-style `$` prompt, slide-in animations
- **ADK Showcase version** — updated badge to v0.16.1

## [0.16.1] - 2026-03-17

### Added

- **ADK Showcase component** (`docs-site/src/components/ADKShowcase.astro`) — animated hero section on the docs homepage featuring live code preview with line-by-line reveal, 6-card feature grid, terminal install preview, and gradient CTA buttons; ambient orb backgrounds with grid overlay
- **ADK docs-site pages** — 5 content pages completing the ADK sidebar: Defining Agents, Creating Tools, Multi-Agent Teams, Remote Execution, CLI Reference

### Fixed

- **ADK code panel rendering** — replaced `<pre>/<code>` with div-based flex layout to eliminate empty line artifacts (`}` characters) and excessive vertical spacing; compact line height with proper whitespace handling
- **Homepage section order** — moved Agent Execution Pipeline before ADK Showcase; the pipeline is the core of Astromesh and should be the first section after the hero

## [0.16.0] - 2026-03-17

### Added

- **Astromesh ADK** (`astromesh-adk/`) — Python-first Agent Development Kit for building, running, and deploying AI agents with decorator and class APIs
  - **`@agent` decorator** — define agents from async functions; docstring becomes system prompt, body is the run handler with `RunContext` access to `run_default()`, `complete()`, `call_tool()`
  - **`Agent` base class** — class-based agents with lifecycle hooks (`on_before_run`, `on_after_run`, `on_tool_call`) and dynamic system prompts via `system_prompt_fn(ctx)`
  - **`@tool` decorator** — define tools from async functions with auto-generated JSON schema from Python type hints (str, int, float, bool, list, dict, Optional, `X | None`)
  - **`Tool` ABC** — stateful tools with explicit `parameters()` schema, `execute()`, and `cleanup()` lifecycle
  - **`MCPToolSet`** — lazy MCP server integration via `mcp_tools()`; synchronous creation at import time, async discovery on first agent run; supports `*` unpacking in tools list
  - **`AgentTeam`** — multi-agent composition with 4 orchestration patterns: `supervisor` (delegate to workers), `swarm` (agents hand off), `pipeline` (sequential chain), `parallel` (fan-out + aggregate)
  - **Provider resolution** — `"provider/model"` string shorthand (e.g., `"openai/gpt-4o"`, `"ollama/llama3"`) auto-resolves to Astromesh provider instances with API keys from env vars
  - **Memory config builder** — string shorthand (`memory="sqlite"`) or full dict config normalized to Astromesh `MemoryManager` format
  - **Guardrails config builder** — string shorthand (`["pii_detection"]`) expanded with default actions per guardrail type
  - **Remote connection** — `connect()`, `disconnect()`, `remote()` context manager with `contextvars.ContextVar` for async-safe concurrent execution; per-agent `bind()` for targeted remote dispatch
  - **`RunResult`** — structured result with `answer`, `steps`, `trace`, `cost`, `tokens`, `latency_ms`, `model`; built from `TracingContext` span aggregation
  - **`StreamEvent`** — typed events (`"step"`, `"token"`, `"done"`) for streaming agent execution
  - **`RunContext`** — rich context object with `query`, `session_id`, `agent_name`, `user_id`, `memory` accessor, `tools` list, and methods for `run_default()`, `complete()`, `call_tool()`
  - **`Callbacks`** — observational base class (`on_step`, `on_tool_result`, `on_model_call`, `on_error`) distinct from agent lifecycle hooks; errors in callbacks are logged, never propagated
  - **Exception hierarchy** — `ADKError` base with typed subtrees: `AgentError`, `ProviderError`, `ToolError`, `GuardrailError`, `RemoteError` (each with specific subtypes)
  - **`ADKRuntime`** — embedded runtime with `start()`/`shutdown()` lifecycle and context manager support; implicit runtime via `atexit` for scripts
  - **CLI** (`astromesh-adk`) — 5 commands: `run` (one-shot execution), `chat` (interactive terminal), `list` (show agents in file), `check` (validate config, env vars, tools), `dev` (FastAPI dev server with hot reload)
  - **Public API** — 16 exports from `astromesh_adk`: `Agent`, `agent`, `AgentTeam`, `ADKRuntime`, `Callbacks`, `RunContext`, `RunResult`, `StreamEvent`, `Tool`, `tool`, `ToolContext`, `connect`, `disconnect`, `remote`, `mcp_tools`, `AgentWrapper`
- **ADK examples** — `quickstart.py`, `tools_example.py` (decorator + class tools), `multi_agent.py` (pipeline + supervisor teams)
- **ADK documentation** — `docs/ADK_QUICKSTART.md` getting started guide, `docs/ADK_PENDING.md` implementation roadmap
- **Docs-site ADK section** — 7 sidebar entries in Astro Starlight with `introduction.mdx` and `quickstart.mdx` pages
- **ADK design spec** (`docs/superpowers/specs/2026-03-17-astromesh-adk-design.md`) — 16-section approved design covering all ADK subsystems
- **ADK implementation plan** (`docs/superpowers/plans/2026-03-17-astromesh-adk.md`) — 18-task plan with TDD steps, reviewed and approved
- 89 new tests for all ADK modules

### Changed

- **Docs-site sidebar** (`docs-site/astro.config.mjs`) — added "Agent Development Kit" section with 7 pages

## [0.15.4] - 2026-03-12

### Fixed

- **Dockerfile** — create minimal package skeleton (`astromesh/`, `daemon/`, `cli/` with `__init__.py`) before dependency install so hatchling can resolve extras without the full source tree, keeping the dependency layer cacheable

## [0.15.3] - 2026-03-12

### Added

- **`.dockerignore`** — excludes dev/build artifacts (`.git`, `.venv`, `node_modules`, `tests`, `docs`, etc.) from Docker build context for faster, leaner builds

### Changed

- **Dockerfile** — optimized multi-stage build with cache-friendly layer separation: dependencies install before source copy so code changes don't invalidate the dependency cache; extras are now configurable via `ASTROMESH_EXTRAS` build arg (defaults to all runtime extras minus `all`)

## [0.15.2] - 2026-03-12

### Changed

- **Release workflow** — disabled APT repo publish step while public endpoint is pending

### Fixed

- **DevToolkit tab icons** — normalized SVG sizing via CSS (`14px` fixed dimensions) so CLI, Copilot, and VS Code icons render at consistent visual weight

## [0.15.1] - 2026-03-10

### Fixed

- **Dockerfile** — add missing `COPY README.md .` so the build no longer fails when hatchling reads the readme declared in `pyproject.toml`

## [0.15.0] - 2026-03-10

### Added

- **Version badge in docs-site header** (`docs-site/src/components/SocialIcons.astro`) — displays active version (from `pyproject.toml`) as a clickable pill badge next to the GitHub icon, linking to the release page
- **Developer Toolkit component** (`docs-site/src/components/DevToolkit.astro`) — interactive tabbed showcase on the docs homepage highlighting CLI, Copilot, and VS Code Extension with capability cards, accent colors, and "Coming Soon" cluster orchestration callout

### Changed

- **Developer Tools guide** (`docs-site/getting-started/developer-tools`) — restructured into three clear sections (CLI, Copilot, VS Code) with command examples, feature table, and quick reference
- **Docs-site content** — formatting and alignment fixes across architecture, reference, and deployment pages
- **License references in docs** — updated `README.md` and `docs/TECH_OVERVIEW.md` to Apache-2.0 and aligned with canonical `LICENSE`
- **Installation docs** — switched from APT repo URL to GitHub `.deb` releases for clearer install instructions

### Fixed

- **Release packaging** — hardened version checks and packaging scripts for reliable releases

## [0.14.0] - 2026-03-10

### Added

- **VS Code Extension** (`vscode-extension/`) — official extension wrapping `astromeshctl` CLI with zero business logic in the extension
  - **YAML IntelliSense** — JSON Schemas for `*.agent.yaml` and `*.workflow.yaml` with auto-completion, validation, and hover docs (requires Red Hat YAML extension)
  - **Run Agent** — play button on `.agent.yaml` files, extracts agent name from YAML, prompts for query, shows response in Output panel
  - **Run Workflow** — play button on `.workflow.yaml` files with `--workflow` flag passthrough
  - **Workflow Visualizer** — webview DAG panel with color-coded step types (agent=green, tool=yellow, switch=purple), connectors, and goto labels
  - **Traces Panel** — TreeDataProvider sidebar with expandable span trees, auto-refresh (configurable interval), and manual refresh command
  - **Metrics Dashboard** — webview panel with counters grid and histograms table, auto-refresh every 10s, VS Code theme integration
  - **Copilot Chat** — interactive chat panel wrapping `astromesh ask` with user/assistant message bubbles and loading states
  - **Diagnostics** — command wrapping `astromesh doctor` with check-by-check output and health status notification
  - **Status Bar** — daemon status indicator showing agent count, version, mode; click to run diagnostics
  - **CLI Wrapper** (`src/cli.ts`) — `AstromeshCli` class with `exec`, `execJson`, `buildArgs`, `parseJsonOutput` for spawning CLI commands
  - Extension settings: `astromesh.cliPath`, `astromesh.daemonUrl`, `astromesh.traces.autoRefresh`, `astromesh.traces.refreshInterval`
  - 6 extension unit tests (CLI wrapper + traces logic)
- **Developer Tools Guide** (`docs-site/src/content/docs/getting-started/developer-tools.md`) — step-by-step workflow from scaffold to production: Define → Run → Debug → Optimize → Deploy
- **VS Code Extension Reference** (`docs-site/src/content/docs/reference/os/vscode-extension.md`) — full feature reference with installation, settings, and usage
- **Developer Tools doc** (`docs/DEVELOPER_TOOLS.md`) — CLI command table, Copilot, VS Code Extension features, Dashboard overview
- **README Developer Experience section** — toolkit table (CLI, Copilot, VS Code, Dashboard) with 5-command workflow example
- **README Roadmap update** — 10 completed items including VS Code extension, 5 remaining items
- docs-site sidebar entries for Developer Tools and VS Code Extension (42 pages total)

### Changed

- **README Tool System section** — updated to reflect 18 built-in tools, 3 MCP servers, agent tools, webhooks, RAG
- **README Observability section** — expanded with CLI commands, dashboard URL, OTel export, VS Code integration

## [0.13.0] - 2026-03-10

### Added

- **Workflow Engine** — `WorkflowSpec`, `StepSpec`, `StepResult`, `RetryConfig` dataclasses for YAML-defined multi-step workflows (`astromesh/v1 Workflow`)
- **Workflow Loader** — reads `*.workflow.yaml` from `config/workflows/`, validates schema, registers workflows at bootstrap
- **Step Executor** — handles 3 step types: agent (via `runtime.run()`), tool (via `tool_registry.execute()`), switch (Jinja2 conditional with `goto`)
- **Retry & Timeout** — per-step retry with fixed/exponential backoff via `asyncio.sleep`, per-step and workflow-level timeouts via `asyncio.wait_for`
- **Error Handling** — `on_error` field per step (goto another step or `"fail"` to abort); workflow-level `timeout_seconds`
- **Workflow API** — `POST /v1/workflows/{name}/run`, `GET /v1/workflows`, `GET /v1/workflows/{name}` with `set_workflow_engine()` injection pattern
- **Built-in Dashboard** — single-page HTML at `GET /v1/dashboard/` with auto-refreshing (10s) panels for counters, histograms, traces, and workflows; dark theme matching Astromesh branding
- **CLI Workflow Execution** — `astromeshctl run --workflow` now calls `POST /v1/workflows/{name}/run` (replaces Sub-project 4 stub)
- **Example Workflow** — `config/workflows/example.workflow.yaml` (lead qualification pipeline with research → qualify → decide → send-email/log-and-skip)
- 59 new tests for workflow models, loader, executor, engine, API, dashboard, and CLI wiring

### Changed

- **`astromesh/api/main.py`** — mounts `workflows.router` and `dashboard.router` at `/v1`
- **`cli/commands/run.py`** — replaces "not yet implemented" stub with actual workflow API call
- **`cli/templates/workflow.yaml.j2`** — updated with full workflow schema including triggers, steps, retry, and observability config

## [0.12.0] - 2026-03-10

### Added

- **Built-in Tool Framework** — `BuiltinTool` ABC, `ToolResult`/`ToolContext` dataclasses, and `ToolLoader` with auto-discovery for registering tools via `type: builtin` in agent YAML
- **17 Built-in Tools** across 7 categories:
  - **Utilities** — `datetime_now` (timezone-aware), `json_transform` (Jinja2 templates), `cache_store` (key-value sharing between tool calls)
  - **HTTP** — `http_request` (GET/POST/PUT/DELETE/PATCH with localhost blocking), `graphql_query`
  - **Web** — `web_search` (Tavily provider), `web_scrape` (HTML-to-text), `wikipedia` (article summaries)
  - **Files** — `read_file`, `write_file` (both with configurable `allowed_paths` restrictions)
  - **Database** — `sql_query` (SQLite, `read_only: true` by default, blocks INSERT/UPDATE/DELETE/DROP)
  - **Communication** — `send_webhook`, `send_slack` (via webhook), `send_email` (async SMTP via `asyncio.to_thread`)
  - **AI** — `text_summarize` (delegates to agent's model via `model_fn`, skips short text)
  - **RAG** — `rag_query`, `rag_ingest` (wraps existing RAG pipeline)
- **`GET /v1/tools/builtin`** — API endpoint listing all available builtin tools with metadata (name, description, parameters)
- **TracingContext** — lightweight span-based tracing with `start_span()`/`finish_span()`, nested spans, and `to_dict()` serialization
- **Runtime tracing** — `Agent.run()` automatically creates spans for `memory_build`, `prompt_render`, `llm.complete`, `tool.call`, `orchestration`, `memory_persist`; trace attached to result as `result["trace"]`
- **StructuredLogger** — JSON-to-stdout logger with `info()`/`warning()`/`error()`/`debug()` methods
- **Trace collectors** — `StdoutCollector` (JSON to stream), `InternalCollector` (in-memory deque with index), `OTLPCollector` (bridges to existing `TelemetryManager` for OpenTelemetry export)
- **`GET /v1/traces/`** — list traces with optional `?agent=` filter and `?limit=` pagination
- **`GET /v1/traces/{trace_id}`** — retrieve individual trace by ID (404 on miss)
- **`GET /v1/metrics/`** — in-memory counters and histograms (count, sum, avg, min, max)
- **`POST /v1/metrics/reset`** — clear all metrics
- **Ecosystem design spec** (`docs/superpowers/specs/2026-03-10-astromesh-ecosystem-design.md`) — 5 sub-project architecture for tools, observability, multi-agent, CLI/copilot, and VS Code extension
- 93 new tests for all tools, tracing, collectors, APIs, and registry
- **CLI Scaffolding Commands** — `astromeshctl new agent|workflow|tool` generates YAML/Python from Jinja2 templates with interactive prompts and `--force` overwrite support
- **CLI Execution Commands** — `astromeshctl run <agent> "query"` executes agents via REST API; `astromeshctl dev` starts hot-reload dev server with `uvicorn --reload`
- **CLI Observability Commands** — `astromeshctl traces <agent>` lists recent traces; `astromeshctl trace <id>` shows span tree; `astromeshctl metrics` and `astromeshctl cost` show aggregated metrics
- **CLI Tools Commands** — `astromeshctl tools list` shows available builtin tools; `astromeshctl tools test <name> '{args}'` tests tools in isolation
- **CLI Validation** — `astromeshctl validate` checks all `*.agent.yaml` and `*.workflow.yaml` files for schema compliance
- **Copilot Agent** — `astromeshctl ask "question"` runs an astromesh-copilot agent locally with sandboxed filesystem access and `--context` file support; agent YAML at `config/agents/astromesh-copilot.agent.yaml`
- **Agent-as-Tool** — new `type: agent` tool type allows agents to invoke other agents as tools; registered via `register_agent_tool()` with full ToolResult integration
- **Context Transforms** — Jinja2-based data reshaping between agent-to-agent calls via `context_transform` field in tool YAML; uses `_DotDict` for dot-notation access
- **Nested Agent Tracing** — agent-in-agent calls share trace tree via `parent_trace_id` propagation; child agents create spans under parent's trace
- **Circular Reference Detection** — DFS cycle detection at bootstrap prevents infinite agent-as-tool reference loops
- **Multi-agent Composition docs** — new docs-site page covering agent-as-tool, context transforms, and supervisor/swarm integration
- 68 new tests for CLI commands, agent-as-tool, context transforms, supervisor/swarm agent integration
- 33 CLI tests + 35 multi-agent tests

### Changed

- **License** — consolidated into single `LICENSE` file (Apache 2.0), removed `LICENSE.md`
- **NOTICE.md** — updated repo URL, added managed runtime and enterprise support to commercial offerings
- **Repo rename** — all references to `astromech-platform` replaced with `astromesh` across docs, configs, CI, Helm chart, Dockerfile, packaging, and docs-site (29 files, 78 occurrences)
- **README CI badge** — CI badge now tracks `main` branch instead of `develop`
- **Docs site visual redesign** — replaced emoji icons with SVG Lucide icons across all landing page components for consistent cross-platform rendering
- **PipelineDiagram** — redesigned with gradient icon circles, numbered steps, dashed SVG connectors, glow effects, and staggered animations; each step is now a clickable link to its relevant docs page; responsive flex layout (no horizontal scroll)
- **FeatureCards** — per-card accent colors with tinted SVG icon backgrounds, refined expand/collapse chevron
- **DeploymentTabs** — dark chrome tab bar with per-mode SVG icons, unified glass-morphism surface
- **AgentExample** — macOS-style window chrome (traffic light dots), uppercase response label
- **Custom CSS** — replaced Inter font with DM Sans + JetBrains Mono; added custom design tokens (`--am-glow`, `--am-surface`, `--am-border`) for cohesive aerospace aesthetic
- **Color palette rebrand** — accent palette shifted from blue (`#3b82f6`) to logo-derived cyan (`#00d4ff`); updated all CSS variables, component fallback values, and gradient endpoints (`#06b6d4`) across `custom.css`, `PipelineDiagram`, `FeatureCards`, `DeploymentTabs`, and `AgentExample`
- **`astromesh/runtime/engine.py`** — `_build_agent()` now resolves `type: builtin` tools via `ToolLoader`; `Agent.run()` wrapped with `TracingContext` for automatic span collection
- **`astromesh/api/main.py`** — mounts `traces` and `metrics` routers at `/v1`
- **`astromesh/observability/collector.py`** — refactored with `Collector` ABC; added `OTLPCollector` bridging to OpenTelemetry
- **`astromesh/core/tools.py`** — added `ToolType.AGENT` enum, `agent_config`/`context_transform` fields to `ToolDefinition`, `register_agent_tool()` and `set_runtime()` methods, Jinja2 context transform execution in AGENT branch
- **`astromesh/orchestration/supervisor.py`** — delegates to workers via `tool_fn` instead of direct `model_fn` calls, enabling agent-as-tool delegation
- **`astromesh/orchestration/swarm.py`** — handoffs now use `tool_fn` to invoke agent tools, supporting `type: agent` handoff targets
- **`astromesh/runtime/engine.py`** — wires `type: agent` tools in `_build_agent()`, passes runtime reference to ToolRegistry, adds `_detect_circular_refs()` DFS at bootstrap, `parent_trace_id` propagation
- **`astromesh/observability/tracing.py`** — `start_span()` now accepts optional `parent_span_id` parameter for explicit parent override
- **`cli/main.py`** — registered 8 new command groups (new, run, dev, traces, metrics, tools, validate, ask)
- **`cli/client.py`** — added `api_post_with_timeout()` and `api_get_params()` helper methods
- **`cli/output.py`** — added Rich formatters: `print_trace_list()`, `print_trace_tree()`, `print_metrics_table()`, `print_cost_table()`, `print_tool_list()`

### Added (docs-site)

- **Dark mode lock** — theme toggle removed via Starlight `ThemeSelect` component override; dark mode is now permanent with CSS fallback for any light-theme tokens
- **Astromesh logo** in docs-site landing page hero with blue glow drop-shadow and entrance animation
- "Read full pipeline documentation" CTA button below pipeline diagram linking to `/architecture/agent-pipeline/`
- **README badges** — CI, Release, Docs (workflow status), Version, License, Python version
- **README navigation links** — Documentation site, Quick Start, Releases centered below badges
- Docs site link as primary documentation entry point in README
- Additional doc references in README: Maia guide, Dev quickstart, Installation

### Changed (docs-site)

- **README** — clone URL updated from `your-org` to `monaccode`

### Fixed

- "Get Started" hero button now correctly links to `/astromesh/getting-started/what-is-astromesh/` (was missing `/astromesh` base path)
- Docs CI workflow updated to Node 22 for Astro 5.x compatibility
- Removed broken GitHub raw logo image from landing page
- WhatsApp integration docs formatting fix
- Deployment options table in "What is Astromesh?" now uses "View guide →" link text instead of repeating the deployment name

## [0.11.0] - 2026-03-09

### Added

- **Docker Hub pre-built image** — `monaccode/astromesh:latest` with smart entrypoint that generates config from environment variables (`docker/entrypoint.sh`)
- Entrypoint supports `ASTROMESH_ROLE`, `ASTROMESH_MESH_ENABLED`, `ASTROMESH_NODE_NAME`, `ASTROMESH_SEEDS`, `ASTROMESH_PORT` env vars for zero-config deployment
- `ASTROMESH_AUTO_CONFIG=false` opt-out for users mounting their own `runtime.yaml`
- **4 Docker Compose recipes** (`recipes/`) — pre-built image, no source checkout needed:
  - `single-node.yml` — single full node with Ollama
  - `mesh-3node.yml` — gateway + worker + inference with Maia gossip discovery
  - `mesh-gpu.yml` — mesh with NVIDIA GPU acceleration for Ollama
  - `dev-full.yml` — full stack with Prometheus, Grafana, and OpenTelemetry Collector
- **Docker Hub CI** — `build-docker` job in `.github/workflows/release.yml` pushes `monaccode/astromesh:<version>` and `monaccode/astromesh:latest` on release tags
- **Maia Developer Guide** (`docs/MAIA_GUIDE.md`) — hands-on guide with recipes reference, environment variables, config generation, profiles, scaling, troubleshooting
- **Documentation site** (`docs-site/`) — Starlight (Astro) static site with 37 pages:
  - Interactive landing page with animated pipeline diagram, expandable feature cards, deployment tabs with copy-to-clipboard, and agent YAML split-pane example
  - Getting Started (4 pages): What is Astromesh, Installation, Quick Start, Your First Agent
  - Architecture (4 pages): Overview, Four-Layer Design, Agent Execution Pipeline, K8s Architecture
  - Configuration (6 pages): Init Wizard, Agent YAML Schema, Providers, Runtime Config, Profiles, Channels
  - Deployment (7 pages): Standalone, Astromesh OS, Docker Single, Docker Maia, Docker Maia+GPU, Helm/K8s, ArgoCD/GitOps
  - Advanced (4 pages): Rust Extensions, WhatsApp Integration, Observability, Maia Internals
  - Reference (11 pages): Runtime Engine, Model Router, Tool Registry, Memory Manager, Daemon, CLI, Gossip Protocol, Scheduling, Env Vars, API Endpoints, CLI Commands
- **Docs CI** — `.github/workflows/docs.yml` auto-deploys to GitHub Pages on push to `develop`
- 4 interactive Astro components: `PipelineDiagram`, `FeatureCards`, `DeploymentTabs`, `AgentExample`

### Changed

- `Dockerfile` — added entrypoint script, ENV defaults, changed ENTRYPOINT from `astromeshd` to `/usr/local/bin/entrypoint.sh`
- `docs/ASTROMESH_MAIA.md` — added pointer to MAIA_GUIDE.md developer guide
- `docs/DEV_QUICKSTART.md` — added reference to `recipes/` for pre-built image users
- `.gitignore` — added `docs-site/node_modules/`, `docs-site/dist/`, `docs-site/.astro/`

## [0.10.0] - 2026-03-09

### Added

- **`astromeshctl init` wizard** — interactive setup command that guides developers from zero to a running node: role selection, provider configuration, mesh setup, config file generation, and validation (`cli/commands/init.py`)
- Wizard supports `--non-interactive` mode for CI/scripting (defaults: role=full, provider=ollama)
- Wizard supports `--dev` flag to force local `./config/` mode even as root
- Provider auto-detection: checks Ollama connectivity, prompts API keys for OpenAI/Anthropic, writes `.env` file
- Mesh configuration step for non-full roles: node name, seed URLs, gossip parameters
- Config validation step reusing `astromeshctl config validate` logic
- Sample agents automatically copied to `{config_dir}/agents/` during init
- **One-liner install script** (`packaging/get-astromesh.sh`) — `curl | bash` installer with OS detection, APT repo setup, Python version check, and Docker fallback for non-Debian systems
- **Makefile** with developer targets: `dev-single`, `dev-mesh`, `dev-stop`, `dev-logs`, `test`, `test-cov`, `lint`, `fmt`, `build-deb`, `build-rust`
- **Developer Quick-Start guide** (`docs/DEV_QUICKSTART.md`) — prerequisites, single-node setup, Docker mesh, first agent, Makefile reference, troubleshooting
- Tests for init wizard: profile copy, provider generation (ollama/openai/anthropic), `.env` writing, idempotency, non-interactive mode, validation, dev mode, agents directory (10 new tests, 342 total)

### Changed

- `packaging/systemd/astromeshd.service` — added `EnvironmentFile=-/etc/astromesh/.env` for API key injection
- `packaging/scripts/postinstall.sh` — added hint to run `astromeshctl init` after package install
- `cli/main.py` — registered `init` command

### Fixed

- Version assertions in `test_cli.py` and `test_daemon_integration.py` updated from hardcoded `0.7.0` to match current version

## [0.9.0] - 2026-03-09

### Added

- **APT package distribution** — users can install Astromesh via `apt install astromesh` from a GitHub Pages-hosted APT repository
- `nfpm.yaml` — package definition for nfpm: self-contained Python venv at `/opt/astromesh/venv/`, symlinks to `/usr/bin/`, config files as conffiles (preserved on upgrade)
- Maintainer scripts (`packaging/scripts/`):
  - `preinstall.sh` — idempotent `astromesh` system user/group creation
  - `postinstall.sh` — runtime dirs, permissions, systemd enable (no auto-start)
  - `preremove.sh` — stop and disable service
  - `postremove.sh` — cleanup on purge (data, logs, user), daemon-reload always
- `packaging/build-deb.sh` — build orchestration: extracts version from pyproject.toml, creates venv with `[cli,daemon]` extras, strips `__pycache__`, runs nfpm
- `.github/workflows/release.yml` — CI/CD pipeline triggered on `v*` tags:
  - `build-deb` job: builds `.deb` package
  - `publish-apt-repo` job: updates GitHub Pages APT repository with signed metadata (GPG)
  - `release-assets` job: uploads `.deb` to GitHub Releases
- `build-deb-test` job in CI workflow — verifies `.deb` builds correctly on every PR
- `docs/INSTALLATION.md` — user-facing guide: APT repo setup, configuration, service management, upgrading, uninstalling

### Changed

- `packaging/systemd/astromeshd.service` — `ExecStart` updated from `/opt/astromesh/bin/astromeshd` to `/opt/astromesh/venv/bin/astromeshd`

## [0.8.0] - 2026-03-09

### Added

- **Astromesh Mesh** — gossip-based distributed multi-node agent execution
- **MeshManager** (`astromesh/mesh/manager.py`) — HTTP gossip protocol with periodic heartbeats, failure detection (alive → suspect → dead), and seed-based cluster join/leave
- **LeaderElector** (`astromesh/mesh/leader.py`) — bully algorithm leader election (highest node ID wins), automatic re-election on leader failure
- **Scheduler** (`astromesh/mesh/scheduler.py`) — two-level scheduling: least-loaded agent placement across worker nodes, least-connections request routing
- **NodeState/ClusterState** (`astromesh/mesh/state.py`) — mesh data models with serialization, gossip merge (keep latest heartbeat), and alive node filtering
- **MeshConfig** (`astromesh/mesh/config.py`) — configuration for mesh networking: seeds, heartbeat/gossip intervals, failure/dead timeouts, gossip fanout
- **Mesh API endpoints** (`astromesh/api/routes/mesh.py`) — `POST /v1/mesh/join`, `/leave`, `/heartbeat`, `/gossip`, `/election`, `GET /v1/mesh/state`
- **PeerClient.from_mesh()** — bridges mesh discovery into existing peer forwarding infrastructure; dynamic peers from cluster state replace static config
- `astromeshctl mesh status` — mesh cluster summary (nodes, leader, alive/suspect/dead counts)
- `astromeshctl mesh nodes` — Rich table with all nodes: name, URL, services, agents, load, status, leader flag
- `astromeshctl mesh leave` — graceful mesh departure
- Mesh-enabled config profiles: `mesh-gateway.yaml`, `mesh-worker.yaml`, `mesh-inference.yaml` (`config/profiles/`)
- Docker Compose gossip mesh for local development (`docker/docker-compose.gossip.yml`)
- Background gossip and heartbeat loops in daemon with graceful cleanup on shutdown
- `GET /v1/system/status` now includes `mesh` section (node_id, leader, cluster_size, status)
- `psutil` optional dependency for CPU/memory load metrics (`[mesh]` extra)
- Mesh design and implementation plan documents (`docs/plans/2026-03-09-astromesh-mesh-*.md`)
- Tests for all mesh components: state, config, manager, leader, scheduler, API, PeerClient bridge, daemon wiring, and 3-node integration (78 new tests, 332 total)

### Changed

- `daemon/astromeshd.py` parses `spec.mesh` from runtime.yaml, creates MeshManager/LeaderElector when enabled, starts gossip/heartbeat background loops
- `PeerClient` extended with `from_mesh()` classmethod for dynamic peer discovery
- `cli/main.py` registers `mesh` command group
- `cli/client.py` adds `api_post()` helper

## [0.7.0] - 2026-03-09

### Added

- **ServiceManager** (`astromesh/runtime/services.py`) — controls which subsystems (api, agents, inference, memory, tools, channels, rag, observability) are active on each node
- **PeerClient** (`astromesh/runtime/peers.py`) — HTTP client for inter-node communication with round-robin load balancing, health checks, and request forwarding
- Config profiles for common node roles: `full.yaml`, `gateway.yaml`, `worker.yaml`, `inference.yaml` (`config/profiles/`)
- Conditional bootstrap in AgentRuntime — only initializes subsystems enabled by ServiceManager
- `spec.services` and `spec.peers` configuration sections in `runtime.yaml`
- `astromeshctl peers list` command — display peer nodes with services and connectivity status
- `astromeshctl services` command — display enabled/disabled services on the current node
- Universal multi-stage Dockerfile for all node roles (`Dockerfile`)
- Docker Compose mesh configuration for multi-node local development: gateway + worker + inference nodes (`docker/docker-compose.mesh.yml`)
- `/v1/system/status` now includes `services` (enabled map) and `peers` (list with health)
- `/v1/system/doctor` now checks peer connectivity in addition to local health
- Phase 2 design and implementation plan documents (`docs/plans/2026-03-09-astromesh-os-phase2-*.md`)
- Tests for ServiceManager, PeerClient, conditional bootstrap, mesh integration, CLI commands, and API extensions (7 new test files, 254 total tests passing)

### Changed

- `AgentRuntime` accepts optional `service_manager` and `peer_client` parameters (backward compatible — all services enabled when omitted)
- `daemon/astromeshd.py` parses `spec.services` and `spec.peers` from runtime.yaml, wires into runtime
- `cli/main.py` registers `peers` and `services` command groups

## [0.6.0] - 2026-03-09

### Added

- `astromeshd` daemon — single-process async runtime daemon with systemd integration (`daemon/astromeshd.py`)
- Auto-detection of config directory: `/etc/astromesh/` (system mode) vs `./config/` (dev mode)
- PID file management and graceful shutdown via SIGTERM/SIGHUP signal handling
- systemd notify support via `sdnotify` for `Type=notify` service readiness
- `astromeshctl` CLI management tool built with Typer + Rich (`cli/`)
- CLI `status` command — daemon uptime, version, mode, loaded agents count
- CLI `doctor` command — system health checks with per-provider diagnostics
- CLI `agents list` command — display loaded agents in Rich table
- CLI `providers list` command — display configured model providers
- CLI `config validate` command — offline YAML validation without starting daemon
- All CLI commands support `--json` flag for machine-readable output
- `GET /v1/system/status` API endpoint — version, uptime, mode, PID, agents count
- `GET /v1/system/doctor` API endpoint — runtime and provider health checks
- systemd unit file with security hardening: `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp` (`packaging/systemd/astromeshd.service`)
- Installation script for Linux system deployment: creates `astromesh` user, filesystem layout, permissions (`packaging/install.sh`)
- Filesystem layout convention: `/etc/astromesh/` (config), `/var/lib/astromesh/` (state), `/var/log/astromesh/` (logs), `/opt/astromesh/` (binaries)
- `cli` and `daemon` optional dependency groups in `pyproject.toml`
- `astromeshd` and `astromeshctl` console script entry points
- Design documents for Astromesh OS phases 1-4 (`docs/plans/2026-03-09-astromesh-os-*.md`)
- Tests for daemon, CLI, system API, and integration (4 new test files)

### Changed

- Registered system routes in FastAPI app (`astromesh/api/main.py`)

## [0.5.0] - 2026-03-09

### Added

- Production-grade Helm chart for Kubernetes deployment (`deploy/helm/astromesh/`)
- Helm chart core: Deployment, Service, Ingress, HPA, ConfigMaps, Secrets, ServiceAccount
- Bitnami PostgreSQL and Redis as hybrid subchart dependencies (disableable for external services)
- Ollama as optional subchart for local LLM inference
- vLLM deployment and service templates with GPU scheduling and configurable model/args
- HuggingFace TEI (Text Embeddings Inference) parametrized templates supporting N instances (embeddings, reranker)
- HuggingFace token authentication (`secret-hf-token.yaml`) for gated model downloads
- kube-prometheus-stack and OpenTelemetry Collector as optional observability subcharts
- Auto-wiring of OTel collector endpoint when subchart is enabled (`astromesh.otel.endpoint` helper)
- External Secrets Operator integration with provider-agnostic `SecretStore` and `ExternalSecret` templates
- ArgoCD `ApplicationSet` for automated multi-environment GitOps deployment (`deploy/gitops/argocd/`)
- Custom Resource Definitions for future Kubernetes Operator (`deploy/helm/astromesh/crds/`):
  - `agents.astromesh.io` — Agent lifecycle management
  - `providers.astromesh.io` — LLM provider configuration
  - `channels.astromesh.io` — Channel integration management
  - `ragpipelines.astromesh.io` — RAG pipeline configuration
- Environment-specific values profiles: `values-dev.yaml`, `values-staging.yaml`, `values-prod.yaml`
- Comprehensive Kubernetes deployment guide (`docs/KUBERNETES_DEPLOYMENT.md`)
- Design documents for all 6 implementation phases (`docs/plans/2026-03-09-*.md`)

### Changed

- Updated `.gitignore` with Helm subchart tarball exclusion (`deploy/helm/astromesh/charts/*.tgz`)

## [0.4.0] - 2026-03-08

### Added

- Rust native extensions (`astromesh._native`) via PyO3 for CPU-bound hot paths (5-50x speedup)
- `native/src/chunking.rs` — Fixed, Recursive, Sentence chunkers with zero-copy UTF-8 slicing + cosine similarity + semantic grouping
- `native/src/guardrails.rs` — `RustPiiRedactor` with pre-compiled regex (email, phone, SSN, CC) + `RustTopicFilter` using Aho-Corasick single-pass automaton
- `native/src/tokens.rs` — `RustTokenBudget` for fast token budget selection with `split_whitespace` fallback
- `native/src/ratelimit.rs` — `RustRateLimiter` with `VecDeque` sliding window (O(1) cleanup vs O(n) in Python)
- `native/src/routing.rs` — `rust_ema_update`, `rust_detect_vision`, `rust_rank_candidates` helpers for model routing
- `native/src/cost_tracker.rs` — `RustCostIndex` with indexed cost/usage queries and `group_by` aggregation
- `native/src/json_parser.rs` — `rust_json_loads` using serde_json for fast JSON → Python object conversion
- Automatic fallback to pure Python when Rust extensions are not compiled (`try/except ImportError`)
- `ASTROMESH_FORCE_PYTHON=1` env var to disable native extensions at runtime
- Parametrized test fixture (`use_native`) for testing both native and Python backends
- Correctness tests for all native modules (`tests/test_native_*.py`)
- Benchmark suite (`tests/benchmarks/`) comparing native vs Python for chunking, guardrails, tokens, rate limiting, routing, cost tracking, and JSON parsing
- `pytest-benchmark>=4.0` dev dependency
- `[tool.maturin]` configuration in `pyproject.toml` for building native extensions
- Native extensions documentation (`docs/NATIVE_ESTENSIONS_RUST.md`)
- `LICENSE.md` — MIT license
- `SECURITY.md` — security policy and vulnerability reporting guidelines
- `CODE_OF_CONDUCT.md` — contributor code of conduct
- `CONTRIBUTING.md` — contribution guidelines
- `GOVERNANCE.md` — project governance model
- `NOTICE.md` — third-party notices
- Project logo (`assets/astromesh-logo.png`)

### Changed

- `astromesh/rag/chunking/{fixed,recursive,sentence,semantic}.py` — delegate to Rust when available
- `astromesh/core/guardrails.py` — delegate PII redaction and topic filtering to Rust when available
- `astromesh/memory/strategies/token_budget.py` — delegate to `RustTokenBudget` when available
- `astromesh/core/tools.py` — delegate rate limiting to `RustRateLimiter` when available
- `astromesh/core/model_router.py` — delegate vision detection and EMA updates to Rust when available
- `astromesh/observability/cost_tracker.py` — mirror records to `RustCostIndex` for indexed queries
- `astromesh/orchestration/patterns.py` — use `rust_json_loads` for JSON parsing in orchestration loops
- Updated `README.md` with Rust Native Extensions section
- Updated `CLAUDE.md` with `maturin develop` and `cargo test` commands
- Updated `.gitignore` with Rust build artifacts (`target/`, `*.so`, `*.pyd`, `*.dylib`)
- Updated `README.md` with project logo

## [0.3.0] - 2026-03-07

### Added

- Base channel abstraction (`ChannelAdapter`, `ChannelMessage`, `MediaAttachment`) for multi-channel support
- Multimedia message handling: images, audio, video, and documents from WhatsApp
- Media-to-LLM content builder (`build_multimodal_query`) with OpenAI vision format output
- Vision auto-detection in `ModelRouter` — automatically routes multimodal queries to vision-capable providers
- Ollama provider multimodal support — converts OpenAI image format to Ollama's native `images` field
- `WhatsAppClient.download_media()` for fetching media via Meta Graph API
- Channel base tests (`tests/test_channels.py`)

### Changed

- `WhatsAppClient` now extends `ChannelAdapter` abstract base class
- Agent pipeline (`AgentRuntime`, orchestration patterns) accepts `str | list[dict]` queries
- `ModelRouter.route()` auto-detects vision requirements from message content
- WhatsApp webhook route uses `ChannelMessage` and `build_multimodal_query` for media processing
- Memory persistence extracts text from multimodal queries for storage, keeps full content in metadata
- WhatsApp assistant agent uses `capability_match` routing with `llava:7b` as primary vision model

## [0.2.0] - 2026-03-06

### Added

- WhatsApp channel integration via Meta Business Cloud API
- WhatsApp webhook handler (GET verification + POST incoming messages)
- WhatsAppClient service with signature validation and message sending
- Channel configuration support (`config/channels.yaml`)
- Sample WhatsApp agent (`whatsapp-assistant.agent.yaml`) optimized for conversational messaging
- WhatsApp integration guide (`docs/whatsapp-integration.md`)
- Integration tests for WhatsApp webhook (20 tests)
- Design document for WhatsApp channel architecture

### Changed

- Updated architecture docs with Channel Adapters layer
- Updated configuration guide with channel configuration section
- Updated README with WhatsApp integration feature

## [0.1.0] - 2026-03-06

### Added

- Integration tests for full agent run with tools
- Docker stack and sample agent configs
- Guardrails engine, full API routes, WebSocket streaming
- Observability — OpenTelemetry tracing, Prometheus metrics, cost tracker
- ML model registry with ONNX/PyTorch serving and training pipelines
- MCP client/server and wire into ToolRegistry
- 5 orchestration patterns wired into AgentRuntime
- RAG pipeline with chunking, embeddings, vector stores, and reranking
- Memory backends (Redis, SQLite, PG, pgvector, ChromaDB, Qdrant, FAISS) and strategies
- Agent Runtime Engine with YAML config loading
- ReAct pattern and MemoryManager with 3 memory types
- ToolRegistry and PromptEngine (Jinja2)
- Phase 0 — Model Router, 6 providers, FastAPI skeleton
- ProviderProtocol, CompletionResponse, RoutingStrategy
- Project scaffolding with uv + pyproject.toml

[Unreleased]: https://github.com/monaccode/astromesh/compare/v0.27.0...HEAD
[v0.27.0]: https://github.com/monaccode/astromesh/compare/v0.26.0...v0.27.0
[0.16.1]: https://github.com/monaccode/astromesh/compare/v0.16.0...v0.16.1
[0.16.0]: https://github.com/monaccode/astromesh/compare/v0.15.4...v0.16.0
[0.15.4]: https://github.com/monaccode/astromesh/compare/v0.15.3...v0.15.4
[0.15.3]: https://github.com/monaccode/astromesh/compare/v0.15.2...v0.15.3
[0.15.2]: https://github.com/monaccode/astromesh/compare/v0.15.1...v0.15.2
[0.15.1]: https://github.com/monaccode/astromesh/compare/v0.15.0...v0.15.1
[0.15.0]: https://github.com/monaccode/astromesh/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/monaccode/astromesh/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/monaccode/astromesh/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/monaccode/astromesh/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/monaccode/astromesh/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/monaccode/astromesh-platform/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/monaccode/astromesh-platform/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/monaccode/astromesh-platform/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/monaccode/astromesh-platform/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/monaccode/astromesh-platform/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/monaccode/astromesh-platform/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/monaccode/astromesh-platform/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/monaccode/astromesh-platform/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/monaccode/astromesh-platform/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/monaccode/astromesh-platform/releases/tag/v0.1.0
