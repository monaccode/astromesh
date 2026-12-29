"""Structured errors for API and runtime (user-facing messages and hints)."""

from __future__ import annotations

import errno
import socket
from typing import Any, ClassVar


class AgentConfigError(ValueError):
    """El YAML de un agente es inválido y por eso el agente no se puede construir.

    Hereda de `ValueError` porque el camino de construcción ya se apoya en eso,
    pero las rutas la distinguen para responder **400** (la config que mandó el
    cliente está mal) en vez de **404** (el agente no existe). Sin esa distinción
    un `spec.program` mal declarado salía como "Agent not found", que manda al
    operador a buscar el problema donde no está.
    """


class AgentRunTimeout(TimeoutError):
    """La corrida pasó `orchestration.timeout_seconds`. Una tool que levanta
    `TimeoutError` por su cuenta NO es esto: no hay plazo de la corrida vencido."""

    def __init__(self, agent: str, timeout_seconds: float):
        super().__init__(f"agent {agent!r} timed out after {timeout_seconds}s")
        self.agent = agent
        self.timeout_seconds = timeout_seconds


class BudgetExceededError(RuntimeError):
    """`spec.budgets.on_exceed: fail`: la corrida pasó un presupuesto declarado.

    `signal` es el `LoopSignal` del corte; `used` el consumo de la corrida y
    `trace` su traza, para que quien factura no pierda lo ya gastado.
    """

    code = "budget_exceeded"

    def __init__(
        self, agent: str, signal: Any, *, used: dict | None = None, trace: dict | None = None
    ):
        super().__init__(f"agent {agent!r}: {signal.reason}")
        self.agent = agent
        self.signal = signal
        self.used = used
        self.trace = trace

    def payload(self) -> dict:
        body = {"error": self.code, "agent": self.agent, **self.signal.as_dict()}
        if self.used is not None:
            body["used"] = self.used
        return body


class ModelProviderError(RuntimeError):
    """All model backends failed or none are configured."""

    def __init__(
        self,
        message: str,
        *,
        hint: str = "",
        code: str = "model_provider_unavailable",
        cause: BaseException | None = None,
    ) -> None:
        self.hint = hint
        self.code = code
        super().__init__(message)
        self.__cause__ = cause


class ProviderBlockedError(ModelProviderError):
    """A provider refused the request on policy grounds; the refusal is final.

    This is not a provider failure: the prompt itself was blocked (for example by the
    Shockfront firewall). The router must not fall over to another candidate, because a
    direct fallback would bypass the firewall, and it must not count the block toward the
    circuit breaker. ``rule`` is the provider's rule code, or ``None`` when it gave none.
    """

    def __init__(
        self,
        message: str,
        *,
        rule: str | None,
        hint: str = "",
        cause: BaseException | None = None,
    ) -> None:
        self.rule = rule
        super().__init__(message, hint=hint, code="model_provider_blocked", cause=cause)


class ProviderOverrideNotAllowed(Exception):
    """A per-request provider override (BYOK) was asked for an agent that cannot take one.
    Refused with 400 and ``code``:

    - ``reason="shockfront"``: the agent's models are managed by Shockfront; the override would
      send the request straight to another provider and skip the firewall.
    - ``reason="chain"``: the agent is a chain; its run is a workflow whose trigger is persisted,
      so the caller's key would be stored, and the chain steps never use the override anyway."""

    code = "provider_override_not_allowed"

    _MESSAGES: ClassVar[dict[str, str]] = {
        "shockfront": (
            "This agent's models are managed by Shockfront; a per-request provider override is "
            "not allowed."
        ),
        "chain": "A per-request provider override is not supported for chain agents.",
    }

    def __init__(self, agent: str, reason: str = "shockfront") -> None:
        self.agent = agent
        self.reason = reason
        super().__init__(self._MESSAGES[reason])

    def payload(self) -> dict:
        return {"error": self.code, "message": str(self)}


class SharedMemoryError(RuntimeError):
    """Base of the errors of Shockfront's shared memory (``/memory/v1``).

    Inherits from `RuntimeError`, not `ValueError`: the run route maps `ValueError` to 404 and
    these errors must never land there. It is not a `ModelProviderError` either."""

    def __init__(
        self,
        message: str,
        *,
        code: str,
        status: int | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        if cause is not None:
            self.__cause__ = cause


class _Unset:
    """Marks a ``status`` argument that was not passed (an explicit ``None`` is honored)."""


_UNSET = _Unset()


class _CodedSharedMemoryError(SharedMemoryError):
    CODE: ClassVar[str] = ""
    STATUS: ClassVar[int | None] = None

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status: int | _Unset | None = _UNSET,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(
            message,
            code=code or self.CODE,
            status=self.STATUS if isinstance(status, _Unset) else status,
            cause=cause,
        )


class SharedMemoryUnknownTypeError(_CodedSharedMemoryError):
    CODE = "memory.unknown_type"
    STATUS = 404


class SharedMemoryNotGrantedError(_CodedSharedMemoryError):
    CODE = "memory.not_granted"
    STATUS = 403


class SharedMemoryInvalidContentError(_CodedSharedMemoryError):
    CODE = "memory.invalid_content"
    STATUS = 400


class SharedMemoryRejectedError(_CodedSharedMemoryError):
    CODE = "memory.rejected"
    STATUS = 422

    def __init__(
        self,
        message: str,
        *,
        rule: str | None = None,
        code: str | None = None,
        status: int | _Unset | None = _UNSET,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, code=code, status=status, cause=cause)
        self.rule = rule


class SharedMemoryQuotaError(_CodedSharedMemoryError):
    CODE = "memory.quota_exceeded"
    STATUS = 429


class SharedMemoryNotFoundError(_CodedSharedMemoryError):
    CODE = "memory.not_found"
    STATUS = 404


class SharedMemoryAuthError(_CodedSharedMemoryError):
    """401 ``edge.unauthorized``, or ``memory.missing_api_key`` before any request is made."""

    CODE = "edge.unauthorized"
    STATUS = 401


class SharedMemoryUnavailableError(_CodedSharedMemoryError):
    """Shockfront memory could not be reached or answered badly.

    This is what ``on_unavailable: closed`` raises, and the API answers it with 503. ``reason``
    is the underlying code (``memory.unavailable``, ``memory.timeout``, ``memory.transport``,
    ``memory.bad_response`` or an unknown 5xx); it equals ``code`` when raised by the client."""

    CODE = "memory.unavailable"
    STATUS = 503

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        reason: str | None = None,
        status: int | _Unset | None = _UNSET,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, code=code or reason, status=status, cause=cause)
        self.reason = reason or self.code

    def payload(self) -> dict:
        return {"error": "shared_memory_unavailable", "message": str(self), "reason": self.reason}


def explain_no_eligible_providers(registered_provider_names: list[str]) -> ModelProviderError:
    """All registered providers were skipped (e.g. circuit open, capability filter)."""
    reg = ", ".join(registered_provider_names) if registered_provider_names else "(none)"
    return ModelProviderError(
        "No model provider is eligible for this request right now.",
        hint=(
            "Providers may be in circuit-breaker cooldown or excluded by routing (e.g. vision/tools). "
            f"Registered slots: {reg}. Wait a minute and retry, or check provider health."
        ),
        code="model_no_eligible_provider",
    )


def explain_model_provider_failure(
    last_error: BaseException | None,
    *,
    candidate_names: list[str] | None = None,
    registered_provider_names: list[str] | None = None,
) -> ModelProviderError:
    """Build a declarative error from the last provider exception (or missing config)."""
    candidates = candidate_names or []
    registered = registered_provider_names or []
    listed = ", ".join(candidates) if candidates else "(none eligible this request)"

    if not registered:
        return ModelProviderError(
            "No LLM providers are configured for this agent.",
            hint=(
                "Define spec.model.primary (and optional fallback) in the agent YAML with a "
                "valid provider (e.g. ollama with endpoint http://127.0.0.1:11434 when the "
                "API runs on the host)."
            ),
            code="model_no_providers",
        )

    if last_error is None:
        return ModelProviderError(
            f"Every configured model provider failed (tried: {listed}).",
            hint=(
                "Check provider health, API keys, and network access. "
                f"Registered slots: {', '.join(registered)}."
            ),
            code="model_all_providers_failed",
        )

    msg = str(last_error).strip()

    def _walk_io() -> tuple[BaseException | None, int | None]:
        cur: BaseException | None = last_error
        seen: set[int] = set()
        while cur is not None and id(cur) not in seen:
            seen.add(id(cur))
            if isinstance(cur, socket.gaierror):
                return cur, cur.errno
            if isinstance(cur, OSError):
                return cur, cur.errno
            cur = cur.__cause__ or cur.__context__
        return None, None

    root, errno_val = _walk_io()

    # DNS / hostname (Windows 11001 WSAHOST_NOT_FOUND; Unix often socket.gaierror)
    dns_errnos = {11001, 11002}
    for name in ("EAI_NONAME", "EAI_FAIL", "EAI_AGAIN"):
        if hasattr(errno, name):
            dns_errnos.add(getattr(errno, name))
    if isinstance(root, socket.gaierror) or (errno_val is not None and errno_val in dns_errnos):
        return ModelProviderError(
            "Could not resolve the LLM server hostname (DNS lookup failed).",
            hint=(
                "If the agent uses a Docker-only hostname (e.g. http://ollama:11434), switch to "
                "http://127.0.0.1:11434 or http://localhost:11434 when running the API on your "
                f"machine. Underlying: {msg}"
            ),
            code="model_dns_resolution_failed",
            cause=last_error,
        )

    if isinstance(root, ConnectionRefusedError) or (
        errno_val is not None and errno_val in (errno.ECONNREFUSED, 10061)
    ):
        return ModelProviderError(
            "Connection refused by the LLM server (nothing is listening on that host:port).",
            hint=(
                "Start Ollama (or your OpenAI-compatible server) and confirm the agent's "
                f"endpoint matches. Underlying: {msg}"
            ),
            code="model_connection_refused",
            cause=last_error,
        )

    if isinstance(root, TimeoutError) or "timeout" in msg.lower():
        return ModelProviderError(
            "The LLM request timed out.",
            hint="Increase timeout in provider config, reduce load, or check server performance.",
            code="model_timeout",
            cause=last_error,
        )

    low = msg.lower()
    if "404" in msg and "api/chat" in low:
        return ModelProviderError(
            "LLM endpoint returned 404 for /api/chat.",
            hint=(
                "Often means the Ollama model name is wrong or not pulled: run "
                "`ollama pull <model>` and match the agent's model field exactly."
            ),
            code="model_ollama_chat_404",
            cause=last_error,
        )

    reg = ", ".join(registered) if registered else "(unknown)"
    return ModelProviderError(
        f"All model providers failed. Last error: {msg}",
        hint=(
            f"Attempted this request: {listed}. Registered: {reg}. "
            "Verify endpoints, API keys, and that services are reachable."
        ),
        code="model_all_providers_failed",
        cause=last_error,
    )


def model_provider_error_payload(exc: ModelProviderError) -> dict[str, Any]:
    """Shape for HTTP JSON responses."""
    return {
        "error": exc.code,
        "message": str(exc),
        "hint": exc.hint,
        "rule": getattr(exc, "rule", None),
    }
