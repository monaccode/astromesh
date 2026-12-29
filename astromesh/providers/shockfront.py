"""Shockfront provider: the `shockfront` source for the Astromesh Agent Runtime.

The agent names an alias from its Shockfront catalog (``model``) and Shockfront's edge routes it
through ``/managed/v1`` to whatever targets the alias has, with the firewall in front. The API
is OpenAI-compatible, so this is ``OpenAICompatProvider`` plus Shockfront's dialect: the key goes
in ``X-Shockfront-Key``, a firewall refusal raises ``ProviderBlockedError`` (before the stream or
in the middle of it), and Shockfront's own error codes get a hint that says what to fix.

The edge authenticates with ``X-Shockfront-Key`` only and ignores ``Authorization``; the latter is
sent anyway because the base class always builds it from the same key.

``estimated_cost()`` is 0 by design: Shockfront meters and enforces the budget itself, and the
alias says nothing about which model, at which price, answered.

The response ``model`` is the alias the agent asked for, not the target model the edge reports:
the alias stays stable across the alias's fail-over targets, and traces show what the agent used.

During an agent run, each request also carries ``X-Shockfront-Session`` with that run's session,
so a late block can quarantine the rest of the conversation. The header is omitted outside a run.

A run may also carry a tenant key in ``connections["shockfront"]``. That key is sent for this
run only and wins over the process key. The shared client is not rebuilt with it, so one
tenant's key cannot stick to the next tenant's request.
"""

from __future__ import annotations

from typing import Any

import httpx

from astromesh.errors import ModelProviderError, ProviderBlockedError

from .openai_compat import OpenAICompatProvider
from .run_key import current_run_key

DEFAULT_ENDPOINT = "https://gw.shockfront.ai/managed/v1"
DEFAULT_KEY_ENV = "SHOCKFRONT_KEY"

# Chunk ids the edge uses to end a stream early. Both carry
# finish_reason "content_filter"; only the id tells a policy cut from a provider failure.
_STREAM_CUT_ID = "shockfront-cut"
_STREAM_UPSTREAM_ERROR_ID = "shockfront-upstream-error"

# Response header the edge sets on every response it produces. A 403 that carries it came from the
# edge itself, not from a proxy or CDN in front of it.
_REQUEST_ID_HEADER = "x-shockfront-request-id"

# One sentence per Shockfront error code. Codes absent here (edge.bad_request,
# edge.rate_limited, edge.upstream_error, upstream_<status>, ...) keep the base hint, which
# points at the endpoint and says the message is verbatim. `{api_key_env}` is the NAME of the
# variable, never its value.
_SHOCKFRONT_HINTS: dict[str, str] = {
    "managed.unknown_model": (
        "The alias is not granted to this agent's key or does not exist; grant it on the "
        "agent's page in the Shockfront console."
    ),
    "managed.routes_unavailable": (
        "Shockfront could not load this agent's routes; retry shortly, and check the agent's "
        "routes in the Shockfront console if it persists."
    ),
    "managed.credential_missing": (
        "The alias's target has no provider key in Shockfront; re-enter it under "
        "Settings → Provider keys in the Shockfront console."
    ),
    "managed.credential_rejected": (
        "The provider key stored in Shockfront was refused; replace it in the console under "
        "Settings → Provider keys."
    ),
    "managed.unsupported_parameter": (
        "Remove or change the parameter {param}, since this alias's target cannot take it."
    ),
    "managed.upstream_exhausted": (
        "Every target of the alias failed; check the targets' providers, or add a target to "
        "the alias in the Shockfront console."
    ),
    "edge.unauthorized": "Shockfront rejected the key; check the key in {api_key_env}.",
}


class ShockfrontProvider(OpenAICompatProvider):
    """An alias from the Shockfront catalog, served by Shockfront's managed endpoint."""

    provider_label = "shockfront"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        config = dict(config or {})
        if config.get("headers"):
            raise ModelProviderError(
                "The shockfront source does not take 'headers'.",
                hint="Shockfront authenticates with the key alone; set 'api_key' or 'api_key_env'.",
                code="model_provider_invalid_headers",
            )
        model = config.get("model")
        if not isinstance(model, str) or not model.strip():
            raise ModelProviderError(
                "The shockfront source needs 'model': the alias from the Shockfront catalog.",
                hint="Set 'model' to an alias granted to this agent's key in the Shockfront console.",
                code="model_provider_invalid_model",
            )
        config["base_url"] = config.get("base_url") or DEFAULT_ENDPOINT
        config["api_key_env"] = config.get("api_key_env") or DEFAULT_KEY_ENV
        super().__init__(config)
        # Set after the base class validated `headers` (there are none), so the reserved-name
        # check never sees it and nothing configured can collide with it. An empty process key
        # leaves this empty; `_get_client` then accepts a tenant key bound for the run.
        if self.api_key:
            self._extra_headers = {"X-Shockfront-Key": self.api_key}

    async def _get_client(self) -> httpx.AsyncClient:
        """Build the shared client. A tenant key can stand in for the process key.

        The tenant key is applied per request, not baked into this client: the
        provider instance is shared by every tenant on the pool.
        """
        if not self.api_key and not current_run_key():
            raise ModelProviderError(
                f"No API key for OpenAI-compatible provider (model '{self.model}').",
                hint=(
                    f"Set the {self.api_key_env} environment variable, pass "
                    f"'api_key' in the provider config, or send the tenant key in "
                    f"the run connections. Endpoint: {self.base_url}"
                ),
                code="model_missing_api_key",
            )
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
                headers={
                    **self._extra_headers,
                    "Authorization": f"Bearer {self.api_key}",
                },
            )
        return self._client

    async def _raise_for_status(self, resp: httpx.Response, model: str) -> None:
        """Turn Shockfront's error bodies into errors that say what happened.

        A 403 whose body has ``error.type == "shockfront_blocked"`` is a firewall block and raises
        ``ProviderBlockedError`` carrying ``error.code`` as the rule. That includes
        ``edge.policy_unavailable`` (the edge has no valid policy bundle) on purpose: failing closed
        is right, since falling over to a direct source would run the agent with no policy at all.
        ``shockfront_error`` bodies get a hint per code. Anything else (not JSON, another error
        type, a blocked type on another status) goes to the base class, unchanged, with one
        exception: a 403 whose body cannot be read or parsed but that carries the edge's request-id
        header raises ``ProviderBlockedError(rule=None)``. The edge answered and refused; without the
        body there is no telling a block from anything else, so it fails closed.
        """
        if not resp.is_error:
            return
        try:
            await resp.aread()
            body = resp.json()
        except (httpx.HTTPError, httpx.StreamError, ValueError):
            # ValueError covers invalid JSON and undecodable text.
            if resp.status_code == 403 and resp.headers.get(_REQUEST_ID_HEADER):
                raise ProviderBlockedError(
                    f"Shockfront refused the request for alias {model!r} (403) and its response "
                    "body could not be read.",
                    rule=None,
                    hint=(
                        "Treated as a firewall block, so it was not retried or sent to a fallback. "
                        "Look up the request id "
                        f"{resp.headers.get(_REQUEST_ID_HEADER)!r} in the Shockfront console."
                    ),
                ) from None
            body = None
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, dict):
            await super()._raise_for_status(resp, model)
            return

        status = resp.status_code
        etype = error.get("type")
        code = error.get("code")
        message = error.get("message", "")

        if status == 403 and etype == "shockfront_blocked":
            raise ProviderBlockedError(
                f"Shockfront blocked the request for alias {model!r}: {message}",
                rule=code,
                hint=(
                    "The firewall refused this request, so it was not retried or sent to a "
                    "fallback (a direct fallback would bypass the firewall). See the decision "
                    "log in the Shockfront console for the rule that matched."
                ),
            )

        if etype == "shockfront_error":
            param = error.get("param")
            text = f"Shockfront returned {status} {code} for alias {model!r}: {message}"
            if param:
                text += f" (param: {param})"
            template = _SHOCKFRONT_HINTS.get(code) if isinstance(code, str) else None
            if template is None:
                hint = (
                    f"The message above is verbatim from Shockfront at {self.base_url}. "
                    "Fix what it names — a rejected request is not a transport failure "
                    "and retrying will reproduce it."
                )
            else:
                hint = template.format(api_key_env=self.api_key_env, param=param or "named above")
            raise ModelProviderError(text, hint=hint, code="model_provider_http_error")

        await super()._raise_for_status(resp, model)

    def _check_stream_chunk(self, chunk_data: dict, model: str) -> None:
        marker = chunk_data.get("id") if isinstance(chunk_data, dict) else None
        if marker == _STREAM_CUT_ID:
            raise ProviderBlockedError(
                f"The edge's output guard cut the stream for alias {model!r} on policy grounds.",
                rule=None,
                hint=(
                    "The output broke a policy mid-stream, so the stream ended and was not "
                    "retried or sent to a fallback. See the decision log in the Shockfront console."
                ),
            )
        if marker == _STREAM_UPSTREAM_ERROR_ID:
            raise ModelProviderError(
                f"The provider behind alias {model!r} failed mid-stream (reported by Shockfront).",
                hint=(
                    "This is a provider failure, not a block; the answer is incomplete. Retry, "
                    "or check the alias's targets in the Shockfront console if it persists."
                ),
                code="model_provider_stream_error",
            )

    def supports_tools(self) -> bool:
        return True

    def supports_vision(self) -> bool:
        # The managed path passes image parts through; the base heuristic reads the alias name,
        # which says nothing about the target.
        return True

    def estimated_cost(
        self, model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0
    ) -> float:
        return 0.0
