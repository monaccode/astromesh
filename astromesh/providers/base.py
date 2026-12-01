"""Base provider types for the Astromesh model routing layer."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, runtime_checkable


class RoutingStrategy(StrEnum):
    """Strategy used by the model router to select a provider."""

    COST_OPTIMIZED = "cost_optimized"
    LATENCY_OPTIMIZED = "latency_optimized"
    QUALITY_FIRST = "quality_first"
    ROUND_ROBIN = "round_robin"
    CAPABILITY_MATCH = "capability_match"


@dataclass
class CompletionResponse:
    """Unified response returned by any provider."""

    content: str
    model: str
    provider: str
    usage: dict
    latency_ms: float
    cost: float
    tool_calls: list = field(default_factory=list)
    # Chain-of-thought emitted by "thinking" models (e.g. Kimi k2.5/k2.6 on
    # Moonshot). Must be echoed back on the assistant tool-call message in the
    # next turn or the provider rejects it; carried here so patterns can do so.
    reasoning_content: str | None = None
    metadata: dict = field(default_factory=dict)


@dataclass
class CompletionChunk:
    """A single chunk emitted while streaming a completion."""

    content: str
    model: str
    provider: str
    done: bool = False
    usage: dict | None = None
    # Tool calls carried by this chunk, already in the canonical
    # {"id", "name", "arguments": <dict>} shape. Empty for providers that do not
    # stream them.
    tool_calls: list = field(default_factory=list)


@dataclass
class ProviderHealth:
    """Tracks the health status of a provider endpoint."""

    is_healthy: bool = True
    last_check: float = 0.0
    consecutive_failures: int = 0
    avg_latency_ms: float = 0.0
    circuit_open: bool = False
    circuit_open_until: float = 0.0


@runtime_checkable
class ProviderProtocol(Protocol):
    """Protocol that every LLM provider adapter must implement."""

    async def complete(self, messages: list[dict], **kwargs) -> CompletionResponse:
        """Return a full completion for the given messages."""
        ...

    async def stream(self, messages: list[dict], **kwargs) -> AsyncIterator[CompletionChunk]:
        """Yield completion chunks for the given messages."""
        ...

    async def health_check(self) -> bool:
        """Return True if the provider is reachable and healthy."""
        ...

    def supports_tools(self) -> bool:
        """Whether this provider supports tool/function calling."""
        ...

    def supports_vision(self) -> bool:
        """Whether this provider supports vision/image inputs."""
        ...

    def estimated_cost(self, model: str, input_tokens: int, output_tokens: int) -> float:
        """Estimate the dollar cost for the given token counts."""
        ...


def read_cached_tokens(usage: dict) -> int:
    """Tokens de entrada servidos desde el caché de prefijo del proveedor.

    Cada proveedor los reporta en un lugar distinto y hay que mirar los tres:

    - `prompt_tokens_details.cached_tokens` — la forma documentada de OpenAI, y
      la que devuelve cualquiera que siga su spec al pie de la letra.
    - `cached_tokens` en la raíz — Moonshot lo duplica ahí.
    - `cache_read_input_tokens` — la clave de Anthropic, que es como LiteLLM la
      normaliza.

    Leer sólo la raíz daba 0 contra OpenAI y Azure, y como `estimated_cost()`
    descuenta los cacheados, el costo se sobreestimaba en silencio. El test que
    cubría esto se había escrito con la forma de Moonshot, el único proveedor
    donde la lectura incompleta funcionaba por casualidad.
    """
    details = usage.get("prompt_tokens_details")
    if isinstance(details, dict) and details.get("cached_tokens"):
        return int(details["cached_tokens"])
    return int(usage.get("cached_tokens") or usage.get("cache_read_input_tokens") or 0)
