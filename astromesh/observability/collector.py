from __future__ import annotations

import json
import sys
from abc import ABC, abstractmethod
from collections import deque
from typing import IO, TYPE_CHECKING

from astromesh.observability.tracing import TracingContext

if TYPE_CHECKING:
    from astromesh.observability.telemetry import TelemetryManager


class Collector(ABC):
    @abstractmethod
    async def emit_trace(self, ctx: TracingContext) -> None: ...

    async def query_traces(self, agent: str | None = None, limit: int = 20) -> list[dict]:
        return []

    async def get_trace(self, trace_id: str) -> dict | None:
        return None


class StdoutCollector(Collector):
    def __init__(self, stream: IO | None = None):
        self._stream = stream or sys.stdout

    async def emit_trace(self, ctx: TracingContext) -> None:
        self._stream.write(json.dumps(ctx.to_dict(), default=str) + "\n")
        self._stream.flush()


class InternalCollector(Collector):
    """In-memory collector for development and small deployments."""

    def __init__(self, max_traces: int | None = 10000):
        self._max_traces = max_traces
        self._traces: deque[dict] = deque()
        self._index: dict[str, dict] = {}

    async def emit_trace(self, ctx: TracingContext) -> None:
        trace_data = ctx.to_dict()
        self._traces.append(trace_data)
        self._index[ctx.trace_id] = trace_data
        if self._max_traces is not None and len(self._traces) > self._max_traces:
            evicted = self._traces.popleft()
            # Sub-agents share the trace_id of their parent: drop the entry only if it is
            # still this trace, not a newer one with the same id.
            if self._index.get(evicted["trace_id"]) is evicted:
                del self._index[evicted["trace_id"]]

    async def query_traces(self, agent: str | None = None, limit: int = 20) -> list[dict]:
        results = list(self._traces)
        if agent:
            results = [t for t in results if t.get("agent") == agent]
        return list(reversed(results))[:limit]

    async def get_trace(self, trace_id: str) -> dict | None:
        return self._index.get(trace_id)


class OTLPCollector(InternalCollector):
    """Bridges TracingContext spans to OpenTelemetry via TelemetryManager."""

    def __init__(
        self,
        telemetry_manager: TelemetryManager | None = None,
        max_traces: int = 1000,
    ):
        super().__init__(max_traces=max_traces)
        self._telemetry = telemetry_manager

    async def emit_trace(self, ctx: TracingContext) -> None:
        await super().emit_trace(ctx)
        if self._telemetry and self._telemetry.get_tracer():
            tracer = self._telemetry.get_tracer()
            for span_data in ctx.to_dict().get("spans", []):
                with tracer.start_as_current_span(span_data["name"]) as otel_span:
                    for k, v in span_data.get("attributes", {}).items():
                        # OTel attributes accept only str/bool/int/float (or sequences thereof);
                        # coerce anything else (lists of dicts, etc.) to str so the span still exports.
                        value = v if isinstance(v, (str, bool, int, float)) else str(v)
                        otel_span.set_attribute(k, value)
            # The BatchSpanProcessor's background timer does not reliably flush under the node's
            # sandboxed unit, and a cold gRPC channel needs a waited export — flush explicitly.
            self._telemetry.flush()
