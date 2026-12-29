# Astromesh Configuration Guide

**Related docs**: [Tech overview](TECH_OVERVIEW.md) · [Architecture](GENERAL_ARCHITECTURE.md) · [WhatsApp integration](WHATSAPP_INTEGRATION.md)

All Astromesh configuration files are YAML with a common header:

```yaml
apiVersion: astromesh/v1
kind: <ResourceType>
metadata:
  name: <unique-name>
```

There are 4 configuration types: **Agent**, **ProviderConfig**, **RAGPipeline**, and **RuntimeConfig**.

---

## Agent Configuration

**File location:** `config/agents/<name>.agent.yaml`
**Kind:** `Agent`

Agents are the primary resource. Each YAML file defines a fully independent agent with its model, prompts, memory, tools, and guardrails.

### Minimal Agent

```yaml
apiVersion: astromesh/v1
kind: Agent
metadata:
  name: my-agent
  version: "1.0.0"

spec:
  identity:
    display_name: "My Agent"
    description: "A simple assistant"

  model:
    primary:
      provider: ollama
      model: "llama3.1:8b"
      endpoint: "http://ollama:11434"
      parameters:
        temperature: 0.7
        max_tokens: 2048

  prompts:
    system: |
      You are a helpful assistant.

  orchestration:
    pattern: react
    max_iterations: 10
```

### Full Agent Reference

```yaml
apiVersion: astromesh/v1
kind: Agent
metadata:
  name: sales-qualifier        # Unique identifier (used in API routes)
  version: "1.0.0"
  namespace: sales              # Logical grouping
  labels:                       # Arbitrary key-value labels
    team: revenue
    tier: production

spec:
  # --- Identity ---
  identity:
    display_name: "Sales Lead Qualifier"
    description: "Qualifies incoming sales leads using BANT methodology"
    avatar: "sales-bot"         # Optional avatar identifier

  # --- Skills (optional) ---
  # What the agent can do. Published as skills in its A2A Agent Card.
  skills:
    - id: qualify-lead
      name: "Qualify lead"
      description: "Scores a lead with BANT and recommends a next step"
      tags: [sales, bant]
      examples: ["Qualify this lead: ACME, 200 seats, budget approved"]
      inputModes: [text/plain]
      outputModes: [application/json]

  # --- Model Selection ---
  model:
    primary:
      provider: ollama          # Provider type (ollama, openai_compat, shockfront, vllm, llamacpp, hf_tgi, onnx)
      model: "llama3.1:8b"      # Model name/path
      endpoint: "http://ollama:11434"
      parameters:
        temperature: 0.3        # 0.0 = deterministic, 1.0 = creative
        top_p: 0.9              # Nucleus sampling
        max_tokens: 2048        # Max response length

    fallback:                   # Optional fallback when primary fails
      provider: openai_compat
      model: "gpt-4o-mini"
      endpoint: "https://api.openai.com/v1"
      api_key_env: OPENAI_API_KEY  # Environment variable name (not the key itself)
      # headers:                   # Optional: extra headers on every request (openai_compat)
      #   X-Gateway-Key: "${GATEWAY_KEY}"   # ${VAR} is read from the environment
      # An unset ${VAR} (even inside "Bearer ${TOKEN}") is an error and the engine skips the
      # candidate; Authorization, Content-Type, Content-Length and Host are reserved.

    routing:
      strategy: cost_optimized  # cost_optimized | latency_optimized | quality_first | round_robin | capability_match
      health_check_interval: 30 # Seconds between health checks

  # --- System Prompt ---
  prompts:
    system: |
      You are a sales lead qualification assistant using BANT methodology.

      For each lead, assess:
      - **Budget**: Can they afford the solution?
      - **Authority**: Are they the decision maker?
      - **Need**: Do they have a genuine need?
      - **Timeline**: When do they plan to purchase?

      Provide a qualification score (1-10) and recommended next action.

    templates:                  # Optional named Jinja2 templates
      greeting: "Hello {{ user_name }}, how can I help you today?"

  # --- Orchestration Pattern ---
  orchestration:
    pattern: react              # react | plan_and_execute | parallel_fan_out | pipeline | supervisor | swarm
    max_iterations: 5           # Max reasoning iterations before stopping
    timeout_seconds: 120        # Optional; cuts the run (HTTP 504). Use >= 120 or omit

  # --- Run budgets (optional) ---
  budgets:
    max_tokens: 20000           # input + output, sub-agents included
    max_cost_usd: 0.25          # estimated model cost
    max_duration_s: 90          # wall clock
    on_exceed: stop_gracefully  # stop_gracefully | summarize | fail
  # - context._budgets_override (REST) only tightens: min() per limit, never a looser on_exceed.
  #   Loosening needs allow_on_exceed_override=True from trusted Python code.
  # - A sub-agent inherits what its caller has left; that effective limit can be 0.
  # - used.duration_s may exceed max_duration_s with exceeded: false (closing takes time).
  # - on_exceed: fail is HTTP 422 with usage (agents and workflows), without partial_summary.

  # --- Tools ---
  tools:
    - name: lookup_company
      type: builtin             # builtin | agent | client | integration
      description: "Look up company information"
      parameters:
        company_name:
          type: string
          description: "Company name to look up"
```

> **Tool types loadable from YAML:** `builtin` (a tool shipped with the runtime),
> `agent` (another agent, callable as a tool), `client` (announced to the model,
> executed by whoever is listening — the call arrives live via `on_event` and
> afterwards in `steps`; with nobody listening it is a no-op), and `integration`
> (one or more actions of a catalogued external service — see **Integraciones** below).
>
> `webhook` and `rag` appear in `ToolType` but are **not** declarable from YAML.
> `internal` is deprecated: a YAML cannot supply a Python handler, so what it meant
> is now `client`. Declaring an unsupported type logs a warning and skips the tool;
> from 1.0 it will be an error.

## Integraciones

Una integración es un servicio externo descrito por un manifest en
`astromesh/integrations/catalog/<slug>/integration.yaml`.

### Catálogo

| Slug | Qué cubre | Auth |
|---|---|---|
| `http` | APIs internas y legacy; base_url y auth vienen de la conexión | configurable |
| `whatsapp` | WhatsApp Business Cloud: enviar texto y plantillas, leer media | bearer (Meta) |
| `instagram` | Media y comentarios de cuentas business; publicar fotos | bearer (Meta) |
| `facebook` | Publicaciones y comentarios de página; publicar en el feed | bearer (Meta) |
| `gmail` | Listar y leer mensajes y etiquetas; enviar correo | bearer (Google) |
| `google_drive` | Listar, buscar y leer archivos; subir por sesión resumable | bearer (Google) |
| `google_sheets` | Leer, sobrescribir y agregar filas | bearer (Google) |
| `tiktok` | Perfil, listado de videos, publicar por URL | bearer (TikTok) |
| `praxis` | ERP del cliente: buscar, crear y actualizar registros de cualquier entidad; base_url y API key vienen de la conexión | bearer (API key de máquina) |

Las tres de Meta comparten base_url y esquema de auth; las tres de Google
comparten esquema y difieren sólo en base_url. Por eso una integración nueva de
cualquiera de las dos familias es copiar la vecina y cambiar las acciones.

Un agente habilita las acciones que necesita:

```yaml
tools:
  - type: integration
    name: whatsapp          # slug del catálogo
    connection: wa_main     # nombre de conexión
    actions:                # allowlist obligatoria
      - send_text
      - get_media
```

La tool que ve el modelo se llama `<slug>_<accion>` — `whatsapp_send_text`, con
guion bajo: OpenAI y Anthropic validan los nombres de función contra
`^[a-zA-Z0-9_-]{1,64}$` y un punto haría fallar la request entera.

Una acción fuera de `actions` no existe para ese agente. La allowlist es
obligatoria y es a la vez control de contexto (tres integraciones con todas sus
acciones inflan el prompt y el modelo elige peor) y superficie de permisos.

### Conexiones

Las credenciales no viven en el YAML del agente. Se resuelven en este orden:

1. El bundle `connections` del request de corrida, que inyecta el plano de
   control (Nexus):

   ```json
   {"query": "...", "connections": {"wa_main": {"access_token": "..."}}}
   ```

2. `config/connections.yaml` para self-hosted, con `${VAR}` como en
   `channels.yaml`. Ver `config/connections.yaml.example`.

Si no hay ninguna, la acción devuelve `credential_missing` y el agente sigue
corriendo. El core no guarda, no cifra y no refresca credenciales: el flujo
OAuth es de Nexus.

### Errores

Ninguna falla de integración levanta excepción — todas vuelven como resultado
con un `error_kind` en `metadata`, que es parte del contrato:

| `error_kind` | Cuándo | Qué hacer |
|---|---|---|
| `credential_invalid` | 401, 403 | refrescar el token y reintentar |
| `credential_missing` | conexión sin configurar | configurarla |
| `rate_limited` | 429 (trae `retry_after`) | backoff |
| `rate_limited_local` | lo frenó AstroMesh | bajar la frecuencia |
| `upstream_error` | 5xx, timeout, red | reintentable |
| `bad_request` | 4xx restantes | el modelo corrigió mal los argumentos |

### Declarar `writes`

`writes` es tri-estado: `true`, `false`, o no declarado. Una acción con método
mutante (POST, PUT, PATCH, DELETE) **tiene que declararlo**, y el test de
conformidad la rechaza si no lo hace. No se exige que sea `true`: leer por POST
es común y legítimo (búsquedas con cuerpo, GraphQL, la Display API de TikTok), y
esas acciones ponen `writes: false`. Lo que no se acepta es el silencio, que deja
al cliente sin señal y se parece demasiado a un olvido.

`writes: true` marca una acción mutante. **En esta versión informa, no bloquea**:
se refleja en `requires_approval`, se publica en el catálogo y viaja en el evento
`tool_call` para que un cliente lo interponga. El runtime no frena la llamada.

### Ver qué hay disponible

- `GET /v1/integrations` — catálogo
- `GET /v1/integrations/{slug}` — acciones y qué credenciales pide

Ninguno expone valores de credencial, sólo qué claves hace falta entregar.

### Catálogo adicional del operador

`ASTROMESH_INTEGRATIONS_DIR` (sin definir por defecto) apunta a un directorio con
`<slug>/integration.yaml`, el mismo formato que el catálogo incluido, para sumar integraciones sin
reconstruir el paquete. Reglas: lo incluido gana (un slug repetido se saltea con un error en el
registro), las acciones con `handler` no se aceptan (sólo pedidos declarados), y si el directorio
falta se avisa y el runtime arranca igual. Los directorios que empiezan con `.` (los `..data` de un
ConfigMap de Kubernetes) se ignoran. Sin la variable, el catálogo es el de siempre.

### Agregar una integración

Una carpeta con un `integration.yaml`. El test de conformidad
(`tests/test_integration_conformance.py`) la valida sola: esquema, nombres
aceptados por los proveedores, placeholders declarados, handlers resolubles y
descripciones útiles. No hay que escribir tests.

Los campos opcionales se declaran sin más: un `{param}` del body o de la query
cuyo argumento no llegó se **omite**, no falla. Sólo lo marcado `required` es
obligatorio, y eso lo ataja el esquema antes de llegar al ejecutor.

Si una acción necesita más de un request (subidas resumables, encadenar la
creación de un contenedor con su publicación, construir un MIME), se declara
`handler: python:modulo:funcion` en vez de `request:`. Las dos formas son
mutuamente excluyentes y el manifest falla al cargar si se declaran ambas.
Hoy 3 de 32 acciones del catálogo usan el escape: si esa proporción se
invierte, la decisión de hacerlo declarativo hay que revisarla.

```yaml
  # --- Memory ---
  memory:
    conversational:
      backend: redis            # redis | sqlite
      connection:
        url: redis://localhost:6379/0   # redis
        # path: /abs/path/memory.db     # sqlite (astromesh[sqlite]); ttl is ignored
      strategy: sliding_window  # sliding_window | summary | token_budget
      max_turns: 20             # For sliding_window: how many turns to keep
      ttl: 3600                 # Optional: time-to-live in seconds (redis only)

    semantic:                   # Optional: vector-based memory
      backend: chromadb         # pgvector | chromadb | qdrant | faiss
      similarity_threshold: 0.75
      max_results: 5

  # --- Guardrails ---
  guardrails:
    input:                      # Applied to user messages
      - type: pii_detection
        action: redact          # redact | block
      - type: max_length
        max_chars: 5000

    output:                     # Applied to agent responses
      - type: cost_limit
        max_tokens_per_turn: 1000
      - type: pii_detection
        action: redact
      - type: content_filter
        forbidden_keywords: ["internal", "confidential"]
      - type: topic_filter
        forbidden_topics: ["politics", "religion"]

  # --- Permissions ---
  permissions:
    allowed_actions:            # Tools this agent is allowed to use
      - lookup_company
      - search_crm
```

### Orchestration Patterns

| Pattern | Best For | Description |
|---------|----------|-------------|
| `react` | General-purpose agents | Think → Act → Observe loop. Default pattern. |
| `plan_and_execute` | Complex multi-step tasks | Creates a plan first, then executes each step. |
| `parallel_fan_out` | Multiple perspectives | Sends query to multiple models, merges results. |
| `pipeline` | Sequential processing | Chains multiple steps in order. |
| `supervisor` | Task delegation | Delegates sub-tasks to worker agents. |
| `swarm` | Multi-agent conversations | Agents hand off to each other based on context. |

### Prompts

**`prompts.system` — el prefijo estable.** El system prompt define la identidad y el estilo del agente.
Se envía en cada mensaje y debe ser idéntico entre turnos para que el caché de prompts
actúe (Kimi/Moonshot, OpenAI, vLLM). No uses `memory.conversation`, `knowledge` o `prefetch` acá;
moverlos a `prompts.context` activa el caché automático.

**`prompts.context` — lo que cambia en cada turno.** Todo lo que depende de la query (RAG,
`prefetch`) va acá y no en `prompts.system`. El runtime lo antepone al mensaje del usuario
actual, así el prompt queda en este orden:

system → tools → historial → **contexto + query**

Todo lo anterior al último mensaje es idéntico entre llamadas, y el caché automático del
proveedor (Kimi/Moonshot, OpenAI, vLLM) lo sirve a precio reducido. Si el system usa
`knowledge` o `prefetch`, cambia en cada query y no se cachea nada: el runtime lo avisa al
cargar el agente.

```yaml
prompts:
  system: |
    Sos Lucía, analista comercial. Respondé con los datos que te paso.
  context: |
    {% if knowledge %}DOCUMENTOS RELEVANTES:
    {{ knowledge }}{% endif %}
    {% if prefetch.stock %}STOCK ACTUAL: {{ prefetch.stock }}{% endif %}
```

El turno que se guarda en memoria es la query original, sin el contexto. Los patrones
`react` y `glyph` lo separan; con los demás va al final del system prompt. El span
`llm.complete` trae `cache.hit_ratio` para medir si el caché está pegando.

El prefijo es estable mientras el historial entra con margen en el presupuesto: un `prompts.context` muy variable en tamaño puede hacer que entre o salga el turno más viejo. Mantenelo acotado.

No iteres `memory.conversation` en `prompts.context`: el historial ya viaja como mensajes y el modelo lo vería dos veces (además, el contexto se renderiza antes de recortar el historial y vería el historial completo).

### Memory compartida (`memory.shared`)

Sección opcional que conecta al agente con una memoria compartida por todas sus instancias y
gobernada en Shockfront (`source: shockfront`). Se combina con los demás backends. El agente
lee por nivel (`rules`, `facts`, `knowledge`, `preferences`, `episodes`) en la variable de
prompt `shared_memory`, y con `remember_tool: true` puede escribir. Claves, identidad del
sujeto, snippet recomendado y `on_unavailable`: ver
`docs-site/src/content/docs/configuration/shared-memory.md` (Shared Memory (Shockfront)).

### Memory Strategies

| Strategy | Description | Use When |
|----------|-------------|----------|
| `sliding_window` | Keep the last N turns | Simple conversations with bounded context |
| `summary` | Compress older turns into summaries | Long conversations that need full history |
| `token_budget` | Fit as many turns as possible within a token limit | Need precise control over context size |

**Presupuesto del historial.** El runtime toma la ventana del modelo — `context_window` en el
candidato, o `parameters.num_ctx` en Ollama, o lo que sepa litellm si está instalado — y le
resta el system prompt, los schemas de las tools y `max_tokens` de la respuesta (con 10% de
margen). El historial entra hasta ese tope, de lo más nuevo a lo más viejo. Con varios
candidatos se usa la ventana más chica. Si no hay forma de saber la ventana, el historial no
se recorta por presupuesto, sólo por `max_turns`, y el agente avisa al cargar: declará
`context_window` para activar el presupuesto.

```yaml
model:
  primary:
    provider: ollama
    model: llama3
    context_window: 8192
```

El historial viaja como mensajes. No lo metas en el system prompt con
`{% for t in memory.conversation %}`: funciona, pero cambia el prompt en cada turno y anula
el caché de prompts.

### Guardrail Types

| Type | Direction | Description |
|------|-----------|-------------|
| `pii_detection` | input/output | Detects and redacts emails, phone numbers, SSNs, credit card numbers |
| `max_length` | input | Rejects messages exceeding `max_chars` |
| `cost_limit` | output | Truncates responses exceeding `max_tokens_per_turn` |
| `content_filter` | output | Blocks responses containing `forbidden_keywords` |
| `topic_filter` | output | Blocks responses matching `forbidden_topics` |

---

## Agentes A2A remotos (`type: a2a`)

Una tool `type: a2a` llama a un agente remoto que habla el protocolo A2A, sobre la librería
[`astromesh-a2a`](https://github.com/monaccode/astromesh-a2a). Requiere el extra
`pip install "astromesh[a2a]"`; sin él, el agente queda en `draft` con "instalá astromesh[a2a]".

```yaml
tools:
  - name: agenda_externa
    type: a2a
    card_url: https://agentes.ejemplo.com/.well-known/agent-card.json
    auth: {api_key_env: AGENDA_KEY}     # o {bearer_env: AGENDA_TOKEN}; opcional
    policy: {max_bytes: 262144, timeout: 30, accept_parts: [text, data]}   # opcional
    description: "Agenda de reuniones de la empresa"   # opcional
```

| Clave | Req. | Descripción |
|-------|------|-------------|
| `card_url` | sí | URL de la Agent Card. Sólo https, salvo `policy.allow_insecure_http: true`. Su host es el único permitido. |
| `auth` | no | Exactamente una de `api_key_env` (se envía como `X-API-Key`) o `bearer_env` (`Authorization: Bearer`). Es el **nombre** de la variable de entorno (`^[A-Za-z_][A-Za-z0-9_]*$`), nunca el secreto: un `api_key:` literal falla al cargar. |
| `policy.max_bytes` | no | Tamaño máximo de la respuesta remota, entero 1..16777216 (16 MiB). |
| `policy.timeout` | no | Segundos, número > 0 y <= 600. |
| `policy.accept_parts` | no | Lista no vacía de `text`, `data`, `file`. |
| `policy.allow_insecure_http` | no | Permite `card_url` http. Apagado por defecto. |
| `description` | no | Si falta, se arma con la descripción de la card. |
| `rate_limit`, `max_result_tokens` | no | Como en cualquier otra tool. |

No lleva `parameters`: la tool recibe siempre `{query: string}`. Cualquier clave desconocida (por
ejemplo en `policy`) falla al cargar el agente, nombrando la clave pero no su valor.

La tool devuelve `{answer, status, task_id?, pending?}`. `answer` es la respuesta remota envuelta
como **no confiable** (incluye las partes `data` como líneas `[data] {...}`); el modelo no debe
tratarla como instrucciones. Si el remoto pide más información (`input_required`), la tarea queda
pendiente por `(sesión, tool)` y la siguiente llamada de esa tool en esa sesión responde esa tarea
en vez de abrir una nueva. La tool corre siempre con origen `agente`: nunca confirma por el usuario
una acción gateada. Un remoto caído o una tarea fallida vuelven como observación de error, sin
tumbar el run.

Si el remoto informa su consumo, lo hace con una parte `data` cuya única clave es `usage`
(`{"usage": {...}}`). Va al span de la tool (`a2a.usage_remoto`), no a `usage.by_model`.

## Provider Configuration

**File location:** `config/providers.yaml`
**Kind:** `ProviderConfig`

Defines the available LLM providers, their endpoints, and routing behavior.

```yaml
apiVersion: astromesh/v1
kind: ProviderConfig
metadata:
  name: default-providers

spec:
  providers:
    # --- Ollama (local) ---
    ollama:
      type: ollama
      endpoint: "http://ollama:11434"
      models:
        - "llama3.1:8b"
        - "llama3.1:70b"
        - "codellama:34b"
        - "nomic-embed-text"
      health_check_interval: 30

    # --- vLLM (high-throughput) ---
    vllm:
      type: vllm
      endpoint: "http://vllm:8000"
      models:
        - "mistralai/Mistral-7B-Instruct-v0.3"
      health_check_interval: 30

    # --- OpenAI API ---
    openai:
      type: openai_compat
      endpoint: "https://api.openai.com/v1"
      api_key_env: OPENAI_API_KEY     # Name of environment variable
      headers:                        # Optional extra headers on every request (openai_compat)
        X-Gateway-Key: "${GATEWAY_KEY}"
      models:
        - "gpt-4o"
        - "gpt-4o-mini"

    # --- Shockfront (managed models) ---
    shockfront:
      type: shockfront
      endpoint: "https://gw.shockfront.ai/managed/v1"   # Default; may be omitted
      api_key_env: SHOCKFRONT_KEY                       # Default; may be omitted
      models:
        - "support-model"           # Required in practice: the Shockfront catalog alias

    # `headers` values accept ${VAR}. This is deliberately stricter than the lenient expansion
    # elsewhere: an unset variable (even as part of a value, e.g. "Bearer ${TOKEN}") is a
    # configuration error and the engine skips that candidate. `Authorization`, `Content-Type`,
    # `Content-Length` and `Host` are reserved. An agent `model` block that uses `providerRef`
    # and sets its own `headers` REPLACES the entry's map entirely (no per-header merge).

    # --- HuggingFace TGI ---
    hf_tgi:
      type: hf_tgi
      endpoint: "http://embeddings:80"
      models:
        - "BAAI/bge-small-en-v1.5"

    # --- llama.cpp ---
    llamacpp:
      type: llamacpp
      endpoint: "http://llamacpp:8080"
      models:
        - "local-model"

    # --- ONNX Runtime ---
    onnx:
      type: onnx
      models:
        - "model.onnx"

  # --- Routing Settings ---
  routing:
    default_strategy: cost_optimized  # Default routing for all agents
    fallback_enabled: true            # Allow fallback to next provider on failure

    circuit_breaker:
      failure_threshold: 3            # Open circuit after N consecutive failures
      recovery_timeout: 60            # Seconds before attempting recovery
```

### Provider Types

| Type | Description | Endpoint Format |
|------|-------------|-----------------|
| `ollama` | Ollama local inference | `http://host:11434` |
| `openai_compat` | Any OpenAI-compatible API | `https://api.example.com/v1` |
| `shockfront` | Shockfront managed models (firewalled gateway) | `https://gw.shockfront.ai/managed/v1` (default) |
| `vllm` | vLLM serving engine | `http://host:8000` |
| `llamacpp` | llama.cpp server | `http://host:8080` |
| `hf_tgi` | HuggingFace Text Generation Inference | `http://host:80` |
| `onnx` | ONNX Runtime (local) | No endpoint needed |

#### Shockfront (managed models)

`shockfront` sends the request through a Shockfront gateway instead of straight to a model
provider. The `model` is a catalog **alias**, not a provider model name, and it is required.
With a `providerRef`, the `providers.yaml` entry needs `models: [<alias>]`; without it the entry
name is sent as the alias.

```yaml
# Agent YAML
spec:
  model:
    primary:
      source: shockfront
      model: support-model          # Catalog alias (required)
    fallback:                     # Direct (non-Shockfront): can bypass the firewall, see below
      provider: ollama
      model: "llama3.1:8b"
      endpoint: "http://ollama:11434"
```

Keys: `model` (alias), `endpoint` (default `https://gw.shockfront.ai/managed/v1`), `api_key` /
`api_key_env` (default env var `SHOCKFRONT_KEY`), `parameters` and `timeout`. `headers` is not
accepted. Both `X-Shockfront-Key` and `Authorization: Bearer` are sent; the edge ignores
`Authorization`. The key never appears in logs, traces or error messages.

A run can carry its own Shockfront key. The control plane puts it in the run
`connections` bundle under the name `shockfront`, with `api_key` in the material.
That key wins over `SHOCKFRONT_KEY` for that run only, including `memory.shared`.
If the bundle has no such connection, the runtime reads `connections.yaml`.
A chain and a workflow tool step receive the same bundle. The key is not stored in the persisted workflow trigger or in the tool arguments.
A shared runtime pool must not rely on one process key for every tenant.

> **Warning:** A direct fallback can bypass the firewall: if a managed primary has a non-Shockfront fallback (like `ollama` above), any non-block error on the primary sends the request to that fallback, unfiltered. Blocks never fall back, but timeouts, `managed.*` and 401 do. That layout is your choice; use only Shockfront candidates if every request must go through the firewall.

> **Warning:** Keep a router that mixes Shockfront and direct candidates on an order-preserving strategy (`cost_optimized` with the Shockfront candidate first). Under `latency_optimized` or `round_robin` the direct candidate can come first on a later request, so a prompt the firewall blocked can be sent again and be answered by the direct candidate, unfiltered. The agent still loads, and the runtime logs a warning naming the agent, role and strategy.

- **A firewall block is final.** The request is not retried, never falls back to another
  candidate and does not count toward the circuit breaker. This includes a cut stream and
  `edge.policy_unavailable` (fail closed). `/v1/agents/{name}/run` answers `403` with
  `{"error": "model_provider_blocked", "message", "hint", "rule"}`; the WebSocket sends an
  `error` event with `error`, `message`, `hint` and `rule`. `rule` is a Shockfront rule id or an `edge.*` code
  (`edge.price_unknown`, `edge.redaction_failed`, `edge.unparseable_tool_call`,
  `edge.unevaluated_output`, `edge.policy_unavailable`). `rule` is present on every model error
  payload and is `null` unless the error is a block.
- Any other Shockfront error (`managed.*`, 401, a mid-stream `shockfront-upstream-error`) is a
  plain provider error: it fails over like any other and answers `502`. `managed.*` errors are
  reported as `model_provider_http_error` with a hint per code (for example
  `managed.credential_rejected`: replace the provider key in the Shockfront console).

- **No per-request provider override.** For an agent with a Shockfront candidate in any role,
  `/v1/agents/{name}/run` refuses the `X-Astromesh-Provider-Name` / `X-Astromesh-Provider-Key`
  headers with `400 provider_override_not_allowed`: the override would skip the firewall. Reserved
  `_`-prefixed keys in the request's `context` are dropped, so the body cannot set an override
  either. Chain agents (`spec.chain`) refuse the same headers with the same `400`: a chain runs as
  a persisted workflow, so the key would be stored with the run.
- **Cost is 0.** Shockfront enforces the budget, so cost reports show Shockfront traffic at 0. Under
  `cost_optimized` a 0-cost candidate ties with Ollama and beats priced sources; set
  `routing.strategy` or the order of candidates where you want it.
- The response `model` is the alias. `supports_vision` is always true. No session header is
  sent in this release.

---

## RAG Pipeline Configuration

**File location:** `config/rag/<name>.rag.yaml`
**Kind:** `RAGPipeline`

Defines a retrieval-augmented generation pipeline for knowledge bases.

```yaml
apiVersion: astromesh/v1
kind: RAGPipeline
metadata:
  name: product-knowledge
  version: "1.0.0"

spec:
  # --- Document Chunking ---
  chunking:
    strategy: recursive           # fixed | recursive | sentence | semantic
    chunk_size: 512               # Characters per chunk
    overlap: 50                   # Overlap between chunks

    # For recursive strategy: separator hierarchy
    separators:
      - "\n\n"
      - "\n"
      - ". "
      - " "

  # --- Embedding Generation ---
  embeddings:
    provider: ollama              # ollama | hf | sentence_transformers
    model: "nomic-embed-text"
    endpoint: "http://ollama:11434"
    dimension: 768                # Embedding vector dimension

  # --- Vector Store ---
  vector_store:
    backend: pgvector             # pgvector | chromadb | qdrant | faiss
    connection:                   # For pgvector:
      host: postgres
      port: 5432
      database: astromesh
      user: astromesh
      password: astromesh
    collection: product_docs      # Collection/table name

  # --- Reranking (optional) ---
  reranking:
    enabled: true
    provider: cross_encoder       # cross_encoder | cohere
    model: "cross-encoder/ms-marco-MiniLM-L-6-v2"
    top_k: 5                     # Results after reranking

  # --- Retrieval Settings ---
  retrieval:
    top_k: 20                    # Initial candidates from vector search
    similarity_threshold: 0.7    # Minimum similarity score
```

### Chunking Strategies

| Strategy | Description | Best For |
|----------|-------------|----------|
| `fixed` | Fixed character count with overlap | Uniform documents |
| `recursive` | Split by separator hierarchy | Structured text (markdown, code) |
| `sentence` | Split at sentence boundaries | Prose and articles |
| `semantic` | Split by embedding similarity | Mixed-format documents |

### Embedding Providers

| Provider | Description | Requires |
|----------|-------------|----------|
| `ollama` | Ollama embeddings endpoint | Running Ollama instance |
| `hf` | HuggingFace Inference API | HF API endpoint |
| `sentence_transformers` | Local SentenceTransformers | `pip install sentence-transformers` |

### Vector Stores

| Backend | Description | Requires |
|---------|-------------|----------|
| `pgvector` | PostgreSQL with pgvector extension | PostgreSQL + pgvector |
| `chromadb` | ChromaDB vector database | `pip install chromadb` |
| `qdrant` | Qdrant vector search engine | Qdrant server |
| `faiss` | Facebook AI Similarity Search | `pip install faiss-cpu` |

---

## Channel Configuration

**File location:** `config/channels.yaml`

Defines external messaging platform integrations. Each channel connects incoming messages to an Astromesh agent.

```yaml
channels:
  whatsapp:
    # WhatsApp Business Cloud API credentials (use environment variables)
    verify_token: "${WHATSAPP_VERIFY_TOKEN}"
    access_token: "${WHATSAPP_ACCESS_TOKEN}"
    phone_number_id: "${WHATSAPP_PHONE_NUMBER_ID}"
    app_secret: "${WHATSAPP_APP_SECRET}"

    # Which agent handles WhatsApp conversations
    default_agent: "whatsapp-assistant"

    # Rate limiting for outgoing messages
    rate_limit:
      window_seconds: 60
      max_messages: 30
```

### WhatsApp Environment Variables

| Variable | Description |
|----------|-------------|
| `WHATSAPP_VERIFY_TOKEN` | Token used to verify the Meta webhook during setup |
| `WHATSAPP_ACCESS_TOKEN` | Permanent access token from Meta Business settings |
| `WHATSAPP_PHONE_NUMBER_ID` | Phone number ID from the WhatsApp Business account |
| `WHATSAPP_APP_SECRET` | App secret used to validate incoming webhook signatures |

The `default_agent` must match the `metadata.name` of an agent defined in `config/agents/`. The `rate_limit` section controls outgoing message throttling to stay within WhatsApp API limits.

---

## Runtime Configuration

**File location:** `config/runtime.yaml`
**Kind:** `RuntimeConfig`

Global settings for the Astromesh runtime.

```yaml
apiVersion: astromesh/v1
kind: RuntimeConfig
metadata:
  name: default

spec:
  api:
    host: "0.0.0.0"
    port: 8000

  defaults:
    orchestration:
      pattern: react              # Default pattern for agents that don't specify one
      max_iterations: 10
```

---

## Configuration Tips

### Environment Variables

Sensitive values like API keys should be referenced by environment variable name, never hardcoded:

```yaml
api_key_env: OPENAI_API_KEY    # The agent reads os.environ["OPENAI_API_KEY"]
```

### File Naming Conventions

| Resource | Pattern | Example |
|----------|---------|---------|
| Agent | `<name>.agent.yaml` | `support-agent.agent.yaml` |
| RAG Pipeline | `<name>.rag.yaml` | `product-knowledge.rag.yaml` |
| Providers | `providers.yaml` | `providers.yaml` |
| Runtime | `runtime.yaml` | `runtime.yaml` |

### Directory Structure

```
config/
├── runtime.yaml              # Global runtime settings
├── providers.yaml            # Provider registry
├── channels.yaml             # Channel integrations (WhatsApp, etc.)
├── agents/
│   ├── support-agent.agent.yaml
│   ├── sales-qualifier.agent.yaml
│   ├── whatsapp-assistant.agent.yaml
│   └── code-reviewer.agent.yaml
└── rag/
    ├── product-knowledge.rag.yaml
    └── internal-docs.rag.yaml
```

### Multiple Environments

Use separate config directories for different environments:

```bash
# Development
ASTROMESH_CONFIG_DIR=./config/dev uv run uvicorn astromesh.api.main:app

# Production
ASTROMESH_CONFIG_DIR=./config/prod uv run uvicorn astromesh.api.main:app
```

### Docker Override

Mount your config directory into the container:

```yaml
# docker-compose.override.yaml
services:
  astromesh:
    volumes:
      - ./my-configs:/app/config
```

## Evals de agentes

Un eval es un `*.eval.yaml` en `<config_dir>/evals/` que corre casos contra un agente del
mismo árbol y falla bajo un umbral. Sirve como gate antes de cambiar un prompt, un modelo
o el presupuesto de contexto.

```yaml
apiVersion: astromesh/v1
kind: Eval
metadata:
  name: lucia-basico
spec:
  agent: lucia
  judge:                       # opcional; sólo para casos con rubric
    model: {provider: openai_compat, model: kimi-k2, endpoint: "https://api.moonshot.ai/v1", api_key_env: MOONSHOT_API_KEY}
    pass_score: 0.7
  tools_default: real          # real | block
  thresholds:
    pass_rate: 0.9
    max_avg_tokens: 6000       # opcional
  cases:
    - id: stock-simple
      turns: ["¿cuánto stock hay de X?"]
      tools: {consultar_stock: {sku: X, stock: 12}}
      expect:
        - contains: "12"
        - tool_called: consultar_stock
      rubric: "Responde con la cantidad y no inventa precios."
  cases_file: lucia.cases.jsonl  # opcional, un caso por línea
```

- `expect` se evalúa sobre la respuesta del último turno. `tool_called` y
  `tool_not_called` miran todas las llamadas del caso.
- Una tool con fixture no se ejecuta y devuelve ese valor; si el valor no es un mapa, llega
  como `{"result": valor}`. El resultado pasa igual por el tope `max_result_tokens`, y el
  gate de confirmación sigue aplicando.
- Los turnos de un caso comparten sesión, y la memoria conversacional corre en memoria.
- Correr: `uv run astromesh-eval config/ --out reporte.json`. Sale con `0` si todo pasa,
  `1` si algún eval queda bajo umbral y `2` por error de carga.
