"""OpenAI-compatible provider adapter for the Astromesh Agent Runtime."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from astromesh.errors import ModelProviderError

from .base import CompletionChunk, CompletionResponse, read_cached_tokens
from .run_key import current_run_key
from .run_session import SESSION_HEADER, current_run_session

# Pricing per 1 000 tokens (input, output) in USD
PRICING: dict[str, tuple[float, float]] = {
    "gpt-4o": (0.0025, 0.0100),
    "gpt-4o-mini": (0.000150, 0.000600),
    "gpt-4-turbo": (0.0100, 0.0300),
    "gpt-4": (0.0300, 0.0600),
    "gpt-3.5-turbo": (0.0005, 0.0015),
    # Moonshot / Kimi (cache-miss), from the vendor's published tables, read
    # 2026-09-08: platform.kimi.ai/docs/pricing/chat-{k26,k27-code,k3}. Divide the
    # per-1M prices there by 1000. `kimi-k2.6` already matched those three numbers
    # before this table listed a source, which is what makes the rest credible.
    #
    # `kimi-k2.5` is RETIRED — Moonshot answers 404 for it since 2026-09-08. The row
    # stays because removing a price rewrites what a past run cost, and nothing can
    # call the model any more anyway.
    #
    # The account balance is NOT a way to confirm these: /v1/users/me/balance settles
    # in arrears (measured 2026-09-08 — two paid calls, balance unchanged 12s later),
    # so a before/after read shows zero and proves nothing.
    "kimi-k2.5": (0.0006, 0.0025),
    "kimi-k2.6": (0.00095, 0.0040),
    "kimi-k2.7-code": (0.00095, 0.0040),
    "kimi-k2.7-code-highspeed": (0.0019, 0.0080),
    "kimi-k3": (0.0030, 0.0150),
    # Google / Gemini, from the vendor's published table, read 2026-09-12:
    # ai.google.dev/gemini-api/docs/pricing. Divide the per-1M prices there by
    # 1000. Only TEXT models are listed: Gemini's image models are billed per
    # image (or per 1M output tokens) and CLARUS calls that API directly without
    # going through this adapter, so a row here would never be read.
    #
    # The three 3.x Flash rows are INTRODUCTORY pricing: the same page says
    # $1.50 / $7.50 per 1M from 2027-01-01. That date is the one thing in this
    # block that expires on its own -- when it passes, these three rows are
    # wrong by 2x and nothing will fail to say so.
    #
    # Gemini bills long context at a higher rate (Pro: $2.00 -> $4.00 input
    # above 200k tokens). This table has one rate per model, so the SHORT-context
    # price is the one listed and a long-context call is UNDER-counted. That is
    # the opposite of the cache-miss choice above; it is recorded here rather
    # than hidden because estimated_cost() has nowhere to put a second rate.
    "gemini-3.8-flash": (0.00075, 0.00375),
    "gemini-3.7-flash": (0.00075, 0.00375),
    "gemini-3.6-flash": (0.00075, 0.00375),
    "gemini-3.5-flash": (0.0015, 0.0090),
    "gemini-3.5-flash-lite": (0.00030, 0.0025),
    "gemini-3.1-flash-lite": (0.00025, 0.0015),
    "gemini-3.1-pro-preview": (0.0020, 0.0120),
    "gemini-2.5-pro": (0.00125, 0.0100),
    "gemini-2.5-flash": (0.00030, 0.0025),
    "gemini-2.5-flash-lite": (0.00010, 0.00040),
    # Meta / Muse Spark Open, served via OpenRouter, read 2026-10-19:
    # openrouter.ai/api/v1/models/meta/muse-spark-open/endpoints. USD 1.25 / 4.25
    # per 1M input/output; divide by 1000. The id contains "/", so declare the
    # provider explicitly (openai_compat) or the engine routes it to litellm.
    "meta/muse-spark-open": (0.00125, 0.00425),
}

# Per-model cached-input rates (each row cites its own source and date).
# A model absent here is charged the cache-MISS rate on its cached tokens, which
# overstates the cost rather than understating it — see estimated_cost().
CACHE_INPUT_PRICING: dict[str, float] = {
    "kimi-k2.5": 0.0001,
    "kimi-k2.6": 0.00016,
    "kimi-k2.7-code": 0.00019,
    "kimi-k2.7-code-highspeed": 0.00038,
    "kimi-k3": 0.00030,
    # Muse Spark Open cached-input read, OpenRouter endpoints page, read 2026-10-19.
    "meta/muse-spark-open": 0.00015,
}


def _provider_label(model: str) -> str:
    """Etiqueta del proveedor derivada del nombre del modelo. El adapter
    OpenAI-compat sirve a OpenAI, Anthropic y Moonshot/Kimi con la misma clase y
    no recibe un identificador de proveedor, así que se deriva del modelo."""
    m = (model or "").lower()
    if m.startswith(("kimi", "moonshot")):
        return "kimi"
    if m.startswith(("meta/", "muse")):
        return "meta"
    if m.startswith("claude"):
        return "anthropic"
    if m.startswith(("gpt", "o1", "o3", "o4", "chatgpt")):
        return "openai"
    return "openai_compat"


# Cuánto del cuerpo del proveedor entra en el mensaje de error. Suficiente para
# el JSON de error de cualquier API compatible; corto para que un ingress que
# devuelve una página de HTML no llene el log ni el `lastError` de quien consume.
_TOPE_CUERPO_ERROR = 800


async def _fallar_si_es_error(resp: httpx.Response, model: str, base_url: str) -> None:
    """Convierte un status de error en un `ModelProviderError` que DICE qué pasó.

    Reemplaza a `resp.raise_for_status()`, que descarta el cuerpo: httpx sólo
    deja "Client error '400 Bad Request' for url ...", y quien opera se queda
    sin lo único que sirve. Las APIs compatibles con OpenAI mandan el motivo
    exacto en el cuerpo —qué campo del payload está mal, qué límite se pasó— y
    eso es lo que hay que propagar.

    Sube por `ModelRouter.route`, que hace `str(last_error)` para armar el error
    final (`errors.py:83`), así que el motivo llega hasta quien invocó al agente.

    Del cuerpo del proveedor, y nunca del request: el payload lleva el prompt y
    los headers la credencial. Acá no se toca ninguno de los dos.
    """
    if not resp.is_error:
        return

    # En el camino de streaming el cuerpo todavía no se leyó. Sobre una
    # respuesta ya leída `aread()` devuelve lo cacheado, así que sirve para los
    # dos usos sin ramificar.
    try:
        await resp.aread()
        cuerpo = " ".join(resp.text.split())[:_TOPE_CUERPO_ERROR]
    except Exception:  # noqa: BLE001  (un cuerpo ilegible no puede tapar el status)
        cuerpo = ""

    raise ModelProviderError(
        f"Provider returned {resp.status_code} for model {model!r}: "
        f"{cuerpo or '(empty response body)'}",
        hint=(
            f"The message above is verbatim from the provider at {base_url}. "
            "Fix what it names — a rejected request is not a transport failure "
            "and retrying will reproduce it."
        ),
        code="model_provider_http_error",
    )


_ENV_REF = re.compile(r"\$\{(\w+)\}")

# Headers the provider or the HTTP stack owns. `authorization` carries the API key;
# the others would corrupt the request framing or routing.
_RESERVED_HEADERS = frozenset(
    {"authorization", "content-type", "content-length", "host", "x-shockfront-session"}
)


def _resolve_headers(raw: Any) -> dict[str, str]:
    """Valida y expande los `headers` extra del provider (p. ej. la llave de un gateway).

    Cada valor acepta `${VAR}`, con la misma sintaxis que `config/channels.yaml`.
    Deliberadamente MÁS ESTRICTO que esa expansión indulgente (variable sin definir
    -> cadena vacía): acá una variable sin definir es un error de configuración, aun
    si es sólo una parte del valor ("Bearer ${TOKEN}"), porque mandar un header de
    credencial a medias sólo falla en el gateway con un 401 que no explica nada. El
    engine captura el error y omite ese candidato.

    `authorization`, `content-type`, `content-length` y `host` están reservados, y
    dos nombres que sólo difieren en mayúsculas son duplicados; todo se compara sin
    distinguir mayúsculas.

    Los VALORES son credenciales: ningún mensaje de error los incluye, sólo los
    nombres de header y de variable.
    """
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise ModelProviderError(
            "'headers' in the provider config must be a mapping of header name to value.",
            code="model_provider_invalid_headers",
        )
    resolved: dict[str, str] = {}
    seen: set[str] = set()
    for name, value in raw.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(value, str):
            raise ModelProviderError(
                f"Invalid provider header {name!r}: names and values must be strings.",
                code="model_provider_invalid_headers",
            )
        lowered = name.strip().lower()
        if lowered == "authorization":
            raise ModelProviderError(
                "The 'Authorization' header cannot be set through 'headers'.",
                hint="Use 'api_key' or 'api_key_env'; the provider builds Authorization itself.",
                code="model_provider_invalid_headers",
            )
        if lowered in _RESERVED_HEADERS:
            raise ModelProviderError(
                f"The {name!r} header cannot be set through 'headers'; the provider owns it.",
                code="model_provider_invalid_headers",
            )
        if lowered in seen:
            raise ModelProviderError(
                f"Provider header {name!r} is declared twice (names differ only in case).",
                code="model_provider_invalid_headers",
            )
        seen.add(lowered)

        missing: list[str] = []

        def _sub(m: re.Match[str], missing: list[str] = missing) -> str:
            val = os.environ.get(m.group(1))
            if not val:
                missing.append(m.group(1))
                return ""
            return val

        expanded = _ENV_REF.sub(_sub, value)
        if missing:
            raise ModelProviderError(
                f"Provider header {name!r} references unset environment variable(s): "
                f"{', '.join(dict.fromkeys(missing))}.",
                hint="Set the variable(s) in the environment; the candidate is skipped until then.",
                code="model_provider_invalid_headers",
            )
        if not expanded:
            raise ModelProviderError(
                f"Provider header {name!r} has an empty value.",
                code="model_provider_invalid_headers",
            )
        resolved[name] = expanded
    return resolved


def _normalize_tool_calls(raw: list[dict] | None) -> list[dict]:
    """Normalize OpenAI nested tool-calls to astromesh's flat canonical shape.

    OpenAI/Anthropic-compat APIs return tool calls as
    {"id", "type", "function": {"name", "arguments": "<json string>"}}.
    astromesh's orchestration patterns and clarus's structured-output consumer
    expect {"id", "name", "arguments": <dict>}.
    """
    normalized: list[dict] = []
    for tc in raw or []:
        fn = tc.get("function", {})
        args = fn.get("arguments", tc.get("arguments", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except json.JSONDecodeError:
                args = {"_raw": args}
        normalized.append(
            {
                "id": tc.get("id", ""),
                "name": fn.get("name") or tc.get("name", ""),
                "arguments": args,
            }
        )
    return normalized


class OpenAICompatProvider:
    """Provider adapter for any OpenAI-compatible API (OpenAI, Azure, etc.)."""

    # Fixed provider label for subclasses that front one service. ``None`` keeps the
    # historical labels: derived from the model in complete(), "openai_compat" in stream().
    provider_label: str | None = None

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        self.base_url: str = config.get("base_url", "https://api.openai.com/v1")
        self.model: str = config.get("model", "gpt-4o")
        self.timeout: float = config.get("timeout", 120.0)
        self.parameters: dict = config.get("parameters", {}) or {}

        env_var = config.get("api_key_env", "OPENAI_API_KEY")
        api_key = config.get("api_key")
        if not api_key:
            api_key = os.environ.get(env_var, "")
        self.api_key: str = api_key
        self.api_key_env: str = env_var
        # Extra headers sent on every request. Values may be credentials: they are
        # kept private and never logged, traced or echoed in errors.
        self._extra_headers: dict[str, str] = _resolve_headers(config.get("headers"))
        self._client: httpx.AsyncClient | None = None

    def _talks_to_shockfront(self) -> bool:
        """True when this provider authenticates to Shockfront.

        The managed source is identified by its label: a pool with no process
        key leaves `X-Shockfront-Key` off the client built at startup, and the
        tenant key arrives only for the run. A gateway configured with that
        header is the other Shockfront path.
        """
        if self.provider_label == "shockfront":
            return True
        return any(name.lower() == "x-shockfront-key" for name in self._extra_headers)

    def _shockfront_session_headers(self) -> dict[str, str]:
        """Per-request Shockfront headers. Empty when the call is not Shockfront.

        The session and a tenant key are per run, so neither can live on the
        client built once at startup. A tenant key overrides the process key
        for this request only. On the managed source the same key is also sent
        as `Authorization`; a gateway keeps its own upstream `Authorization`.
        """
        if not self._talks_to_shockfront():
            return {}
        headers: dict[str, str] = {}
        run_key = current_run_key()
        if run_key:
            headers["X-Shockfront-Key"] = run_key
            if self.provider_label == "shockfront":
                headers["Authorization"] = f"Bearer {run_key}"
        session = current_run_session()
        if session:
            headers[SESSION_HEADER] = session
        return headers

    async def _get_client(self) -> httpx.AsyncClient:
        if not self.api_key:
            raise ModelProviderError(
                f"No API key for OpenAI-compatible provider (model '{self.model}').",
                hint=(
                    f"Set the {self.api_key_env} environment variable, or pass "
                    f"'api_key' in the provider config. Endpoint: {self.base_url}"
                ),
                code="model_missing_api_key",
            )
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
                headers={**self._extra_headers, "Authorization": f"Bearer {self.api_key}"},
            )
        return self._client

    # ------------------------------------------------------------------
    # Override points (subclasses that speak a dialect of the API)
    # ------------------------------------------------------------------

    async def _raise_for_status(self, resp: httpx.Response, model: str) -> None:
        """Raise a ``ModelProviderError`` for an error status; no-op otherwise."""
        await _fallar_si_es_error(resp, model, self.base_url)

    def _check_stream_chunk(self, chunk_data: dict, model: str) -> None:
        """Inspect each parsed ``data:`` chunk before it is read; may raise. No-op here."""

    # ------------------------------------------------------------------
    # ProviderProtocol implementation
    # ------------------------------------------------------------------

    async def complete(self, messages: list[dict], **kwargs: Any) -> CompletionResponse:
        client = await self._get_client()
        model = kwargs.pop("model", self.model)

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
        }
        # Configured parameters first, per-call kwargs win — same precedence as
        # LiteLLMProvider's {**self.parameters, **kwargs}.
        payload.update({**self.parameters, **kwargs})

        start = time.perf_counter()
        resp = await client.post(
            "/chat/completions", json=payload, headers=self._shockfront_session_headers()
        )
        latency_ms = (time.perf_counter() - start) * 1000
        await self._raise_for_status(resp, model)
        data = resp.json()

        choice = data["choices"][0]
        message = choice.get("message", {})
        usage_data = data.get("usage", {})
        input_tokens = usage_data.get("prompt_tokens", 0)
        output_tokens = usage_data.get("completion_tokens", 0)
        cached_tokens = read_cached_tokens(usage_data)
        cost = self.estimated_cost(model, input_tokens, output_tokens, cached_tokens)

        return CompletionResponse(
            content=message.get("content", "") or "",
            model=model,
            provider=self.provider_label or _provider_label(model),
            usage={
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_read_input_tokens": cached_tokens,
            },
            latency_ms=latency_ms,
            cost=cost,
            tool_calls=_normalize_tool_calls(message.get("tool_calls")),
            reasoning_content=message.get("reasoning_content"),
        )

    async def stream(self, messages: list[dict], **kwargs: Any) -> AsyncIterator[CompletionChunk]:
        client = await self._get_client()
        model = kwargs.pop("model", self.model)

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
        }
        payload.update({**self.parameters, **kwargs})

        # TODO: if a streaming consumer ever needs cache tokens, the streamed usage
        # must also carry cache_read_input_tokens (from the final [DONE] chunk) like complete() does.
        async with client.stream(
            "POST",
            "/chat/completions",
            json=payload,
            headers=self._shockfront_session_headers(),
        ) as resp:
            await self._raise_for_status(resp, model)
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data: "):
                    continue
                raw = line[len("data: ") :]
                if raw.strip() == "[DONE]":
                    yield CompletionChunk(
                        content="",
                        model=model,
                        provider=self.provider_label or "openai_compat",
                        done=True,
                    )
                    break
                chunk_data = json.loads(raw)
                self._check_stream_chunk(chunk_data, model)
                delta = chunk_data["choices"][0].get("delta", {})
                yield CompletionChunk(
                    content=delta.get("content", "") or "",
                    model=model,
                    provider=self.provider_label or "openai_compat",
                    done=False,
                )

    async def health_check(self) -> bool:
        try:
            client = await self._get_client()
            resp = await client.get("/models")
            return resp.status_code == 200
        except Exception:  # noqa: BLE001  (cualquier fallo del sondeo significa 'no sano')
            return False

    def supports_tools(self) -> bool:
        return True

    def supports_vision(self) -> bool:
        model_lower = self.model.lower()
        return "vision" in model_lower or "gpt-4o" in model_lower

    def estimated_cost(
        self, model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0
    ) -> float:
        pricing = PRICING.get(model)
        if pricing is None:
            return 0.0
        input_price, output_price = pricing
        cached = max(0, min(cached_tokens, input_tokens))  # cached ⊆ input
        cache_price = CACHE_INPUT_PRICING.get(model, input_price)  # sin tarifa → sin descuento
        return (
            ((input_tokens - cached) / 1000) * input_price
            + (cached / 1000) * cache_price
            + (output_tokens / 1000) * output_price
        )
