"""Presupuestos declarativos de corrida (`spec.budgets`) y `loop_signals`.

Un agente puede declarar en su YAML:

```yaml
spec:
  budgets:
    max_tokens: 20000        # input + output de todas las llamadas al modelo del run
    max_cost_usd: 0.25       # costo estimado (`response.cost`) de esas llamadas
    max_duration_s: 120      # reloj de pared desde el inicio de la corrida
    on_exceed: stop_gracefully   # stop_gracefully | summarize | fail
```

Sin `budgets` (y sin override) la corrida se comporta exactamente como antes.

**Override del control plane (Nexus).** El llamador Python puede pasar
`budgets_override=` a `AgentRuntime.run` / `Agent.run`, o poner el mismo dict en el
context bajo la clave reservada `_budgets_override`. Los techos numéricos se
combinan con `min(spec, override)` cuando ambos existen: un YAML local nunca
puede levantar el techo que fijó el tenant. `on_exceed` del override prevalece
si el override lo declara.

**Sub-agentes.** Su gasto cuenta para quien los llamó, y heredan los tokens y el
costo que a éste le quedan.

**Señales.** Cada corte por presupuesto emite `budget_exceeded` (y `stop` si no es
`fail`); `stop` también al agotar `max_iterations`, `pause_for_approval` cuando una
tool queda esperando confirmación y `phase_change` cuando cambia el rol del modelo.
Una tool o un patrón pueden registrar las suyas con `record_loop_signal`. Las señales
salen en `result["loop_signals"]` y como eventos `loop_signal` del span raíz.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from astromesh.errors import AgentConfigError

ON_EXCEED = ("stop_gracefully", "summarize", "fail")
DEFAULT_ON_EXCEED = "stop_gracefully"
LIMIT_KEYS = ("max_tokens", "max_cost_usd", "max_duration_s")
BUDGET_KEYS = frozenset({*LIMIT_KEYS, "on_exceed"})

SIGNAL_KINDS = ("stop", "pause_for_approval", "phase_change", "budget_exceeded")

#: Clave reservada del context por la que el control plane (Nexus) inyecta techos.
CLAVE_BUDGETS_OVERRIDE = "_budgets_override"


def _numero(valor: Any) -> bool:
    return isinstance(valor, int | float) and not isinstance(valor, bool) and math.isfinite(valor)


@dataclass(frozen=True)
class Budgets:
    max_tokens: int | None = None
    max_cost_usd: float | None = None
    max_duration_s: float | None = None
    on_exceed: str = DEFAULT_ON_EXCEED
    #: Si `on_exceed` venía declarado (para que el override sólo pise si lo dice).
    on_exceed_explicit: bool = False

    @property
    def active(self) -> bool:
        return any(getattr(self, k) is not None for k in LIMIT_KEYS)

    def as_dict(self) -> dict:
        return {
            "max_tokens": self.max_tokens,
            "max_cost_usd": self.max_cost_usd,
            "max_duration_s": self.max_duration_s,
            "on_exceed": self.on_exceed,
        }


def parse_budgets(
    raw: Any, *, agent: str | None = None, source: str = "spec.budgets"
) -> Budgets | None:
    """Valida `spec.budgets` (o un override con la misma forma). None si no está."""
    if raw is None:
        return None
    donde = f"agent {agent!r}: {source}" if agent else source
    if isinstance(raw, Budgets):
        return raw
    if not isinstance(raw, dict):
        raise AgentConfigError(f"{donde} tiene que ser un mapeo, no {type(raw).__name__}")
    desconocidas = sorted(str(k) for k in raw if k not in BUDGET_KEYS)
    if desconocidas:
        raise AgentConfigError(
            f"{donde}: claves desconocidas {desconocidas}; las válidas son {sorted(BUDGET_KEYS)}"
        )
    valores: dict[str, Any] = {}
    if raw.get("max_tokens") is not None:
        v = raw["max_tokens"]
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise AgentConfigError(
                f"{donde}.max_tokens={v!r} no es válido; tiene que ser un entero >= 1"
            )
        valores["max_tokens"] = v
    for clave in ("max_cost_usd", "max_duration_s"):
        if raw.get(clave) is not None:
            v = raw[clave]
            if not _numero(v) or not v > 0:
                raise AgentConfigError(
                    f"{donde}.{clave}={v!r} no es válido; tiene que ser un número > 0"
                )
            valores[clave] = float(v)
    explicito = raw.get("on_exceed") is not None
    if explicito and raw["on_exceed"] not in ON_EXCEED:
        raise AgentConfigError(
            f"{donde}.on_exceed={raw['on_exceed']!r} no es válido; los válidos son {list(ON_EXCEED)}"
        )
    return Budgets(
        **valores,
        on_exceed=raw["on_exceed"] if explicito else DEFAULT_ON_EXCEED,
        on_exceed_explicit=explicito,
    )


def merge_budgets(spec: Budgets | None, override: Budgets | dict | None) -> Budgets | None:
    """Techos efectivos: `min` por límite numérico cuando ambos existen; `on_exceed`
    del override si lo declara. Un override nunca afloja lo que dice el YAML, y el
    YAML nunca afloja lo que dice el override."""
    ov = parse_budgets(override, source=CLAVE_BUDGETS_OVERRIDE) if override is not None else None
    if spec is None:
        return ov
    if ov is None:
        return spec
    limites: dict[str, Any] = {}
    for clave in LIMIT_KEYS:
        a, b = getattr(spec, clave), getattr(ov, clave)
        limites[clave] = a if b is None else b if a is None else min(a, b)
    if ov.on_exceed_explicit:
        on_exceed, explicito = ov.on_exceed, True
    else:
        on_exceed, explicito = spec.on_exceed, spec.on_exceed_explicit
    return Budgets(**limites, on_exceed=on_exceed, on_exceed_explicit=explicito)


@dataclass
class LoopSignal:
    kind: str
    reason: str
    budget_name: str | None = None
    limit: float | int | None = None
    actual: float | int | None = None
    partial_summary: str | None = None
    metadata: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        data: dict[str, Any] = {"kind": self.kind, "reason": self.reason}
        for clave in ("budget_name", "limit", "actual", "partial_summary"):
            valor = getattr(self, clave)
            if valor is not None:
                data[clave] = valor
        if self.metadata:
            data["metadata"] = dict(self.metadata)
        return data


def make_signal(kind: str, reason: str, **extra: Any) -> LoopSignal:
    if kind not in SIGNAL_KINDS:
        raise ValueError(
            f"loop signal kind {kind!r} no es válido; los válidos son {list(SIGNAL_KINDS)}"
        )
    return LoopSignal(kind=kind, reason=str(reason), **extra)


class BudgetStop(BaseException):
    """Corte interno del loop por presupuesto.

    Hereda de `BaseException` como `asyncio.CancelledError`: es control de flujo
    del runtime, no un error que un patrón o Glyph deba atrapar con
    `except Exception` y reintentar.
    """

    def __init__(self, signal: LoopSignal):
        super().__init__(signal.reason)
        self.signal = signal


class BudgetTracker:
    """Consumo de UNA corrida contra sus presupuestos efectivos."""

    def __init__(self, budgets: Budgets, *, clock=time.monotonic):
        self.budgets = budgets
        self._clock = clock
        self.started = clock()
        self.tokens = 0
        self.cost_usd = 0.0
        self.llm_calls = 0
        self.last_content: str | None = None
        #: Tools ya ejecutadas, para no perder los pasos si el corte interrumpe el patrón.
        self.tool_steps: list[dict] = []

    @property
    def elapsed(self) -> float:
        return self._clock() - self.started

    def remaining_s(self) -> float | None:
        if self.budgets.max_duration_s is None:
            return None
        return self.budgets.max_duration_s - self.elapsed

    def add_usage(self, usage: dict | None, cost: Any) -> None:
        self.llm_calls += 1
        if isinstance(usage, dict):
            self.tokens += int(usage.get("input_tokens", 0) or 0) + int(
                usage.get("output_tokens", 0) or 0
            )
        if _numero(cost):
            self.cost_usd += float(cost)

    def used(self, extra_tokens: int = 0, extra_cost: float = 0.0) -> dict:
        """Consumo de la corrida, con lo de los sub-agentes en `extra_*`."""
        return {
            "tokens": self.tokens + extra_tokens,
            "cost_usd": round(self.cost_usd + extra_cost, 6),
            "duration_s": round(self.elapsed, 3),
            "llm_calls": self.llm_calls,
        }

    def headroom(self, extra_tokens: int = 0, extra_cost: float = 0.0) -> Budgets:
        """Lo que queda de tokens y costo: el techo que hereda un sub-agente.
        El tiempo no se hereda: el plazo del padre ya cancela al hijo."""
        b = self.budgets
        return Budgets(
            max_tokens=None
            if b.max_tokens is None
            else max(0, b.max_tokens - self.tokens - extra_tokens),
            max_cost_usd=None
            if b.max_cost_usd is None
            else max(0.0, b.max_cost_usd - self.cost_usd - extra_cost),
        )

    def check(
        self, extra_tokens: int = 0, extra_cost: float = 0.0, check_duration: bool = True
    ) -> LoopSignal | None:
        """La primera señal de presupuesto excedido, o None. Tokens y costo se
        chequean antes de gastar (la llamada que cruza el límite se completa)."""
        b = self.budgets
        tokens = self.tokens + extra_tokens
        cost = self.cost_usd + extra_cost
        if check_duration and b.max_duration_s is not None and self.elapsed >= b.max_duration_s:
            return self._signal("max_duration_s", b.max_duration_s, round(self.elapsed, 3), "s")
        if b.max_tokens is not None and tokens >= b.max_tokens:
            return self._signal("max_tokens", b.max_tokens, tokens, "tokens")
        if b.max_cost_usd is not None and cost >= b.max_cost_usd:
            return self._signal("max_cost_usd", b.max_cost_usd, round(cost, 6), "USD")
        return None

    def duration_signal(self) -> LoopSignal:
        b = self.budgets
        return self._signal("max_duration_s", b.max_duration_s, round(self.elapsed, 3), "s")

    def _signal(self, name: str, limit: Any, actual: Any, unit: str) -> LoopSignal:
        return LoopSignal(
            kind="budget_exceeded",
            reason=f"budget {name} exceeded: {actual} {unit} >= limit {limit} {unit}",
            budget_name=name,
            limit=limit,
            actual=actual,
            metadata={"llm_calls": self.llm_calls},
        )

    def usage_attributes(self, extra_tokens: int = 0, extra_cost: float = 0.0) -> dict:
        b = self.budgets
        attrs: dict[str, Any] = {
            "budget.tokens_used": self.tokens + extra_tokens,
            "budget.cost_usd": round(self.cost_usd + extra_cost, 6),
            "budget.duration_s": round(self.elapsed, 3),
            "budget.on_exceed": b.on_exceed,
        }
        for clave in LIMIT_KEYS:
            valor = getattr(b, clave)
            if valor is not None:
                attrs[f"budget.{clave}"] = valor
        return attrs


@dataclass
class LoopSignalLog:
    signals: list[LoopSignal] = field(default_factory=list)
    root_span: Any = None

    def record(self, signal: LoopSignal) -> LoopSignal:
        self.signals.append(signal)
        if self.root_span is not None:
            self.root_span.add_event("loop_signal", _event_attrs(signal))
        return signal

    def as_list(self) -> list[dict]:
        return [s.as_dict() for s in self.signals]


def _event_attrs(signal: LoopSignal) -> dict:
    attrs: dict[str, Any] = {"loop_signal.kind": signal.kind, "loop_signal.reason": signal.reason}
    for clave in ("budget_name", "limit", "actual"):
        valor = getattr(signal, clave)
        if valor is not None:
            attrs[f"loop_signal.{clave}"] = valor
    for clave, valor in signal.metadata.items():
        if isinstance(valor, str | int | float | bool):
            attrs[f"loop_signal.metadata.{clave}"] = valor
    return attrs


current_loop_log: ContextVar[LoopSignalLog | None] = ContextVar(
    "_current_loop_signals", default=None
)


def record_loop_signal(kind: str, reason: str, **metadata: Any) -> LoopSignal | None:
    """Registra una señal (`stop`, `pause_for_approval`, `phase_change`) en la
    corrida actual. Fuera de una corrida de `Agent.run` no hace nada y devuelve None."""
    log = current_loop_log.get()
    signal = make_signal(kind, reason, metadata=dict(metadata))
    if log is None:
        return None
    return log.record(signal)


#: En una corrida con presupuesto, "cuánto le queda": lo lee un sub-agente.
inherited_headroom: ContextVar[Callable[[], Budgets] | None] = ContextVar(
    "_inherited_budget_headroom", default=None
)
