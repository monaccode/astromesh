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
puede levantar el techo que fijó el tenant. Para `on_exceed` gana el más estricto
(`summarize` < `stop_gracefully` < `fail`); sólo código Python de confianza puede
aflojarlo, con `allow_on_exceed_override=True`.

**Sub-agentes.** Su gasto cuenta para quien los llamó (en vivo, llamada por
llamada), y heredan los tokens y el costo que a éste le quedan y su `on_exceed`
si es más estricto. El límite efectivo heredado puede ser 0.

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
#: Cuánto endurece cada modo: un override o una herencia sólo pueden subir.
SEVERIDAD_ON_EXCEED = {"summarize": 0, "stop_gracefully": 1, "fail": 2}
#: Cotas de cordura: int64 (OTel, bases), USD y 30 días.
MAX_TOKENS = 2**63 - 1
MAX_COST_USD = 1e9
MAX_DURATION_S = 86_400 * 30
LIMIT_KEYS = ("max_tokens", "max_cost_usd", "max_duration_s")
BUDGET_KEYS = frozenset({*LIMIT_KEYS, "on_exceed"})

SIGNAL_KINDS = ("stop", "pause_for_approval", "phase_change", "budget_exceeded")

#: Clave reservada del context por la que el control plane (Nexus) inyecta techos.
CLAVE_BUDGETS_OVERRIDE = "_budgets_override"


def _numero(valor: Any) -> bool:
    if not isinstance(valor, int | float) or isinstance(valor, bool):
        return False
    try:
        return math.isfinite(float(valor))
    except (OverflowError, ValueError):
        return False


def _non_neg_float(valor: Any) -> float:
    """El consumo informado por un proveedor o una traza, como float >= 0.

    Lo que no sirve (bool, NaN, inf, negativo, basura) cuenta 0: nunca envenena la
    suma ni devuelve presupuesto.
    """
    if isinstance(valor, bool):
        return 0.0
    try:
        numero = float(valor)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return numero if math.isfinite(numero) and numero > 0 else 0.0


def _non_neg_int(valor: Any) -> int:
    return int(_non_neg_float(valor))


def _muestra(valor: Any) -> str:
    try:
        return repr(valor)[:100]
    except ValueError:  # un int de miles de dígitos no se puede imprimir
        return "<entero demasiado grande>"


def _mas_estricto(a: str, b: str) -> str:
    return max(a, b, key=SEVERIDAD_ON_EXCEED.__getitem__)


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
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MAX_TOKENS:
            raise AgentConfigError(
                f"{donde}.max_tokens={_muestra(v)} no es válido; "
                f"tiene que ser un entero entre 1 y {MAX_TOKENS}"
            )
        valores["max_tokens"] = v
    for clave, tope in (("max_cost_usd", MAX_COST_USD), ("max_duration_s", MAX_DURATION_S)):
        if raw.get(clave) is not None:
            v = raw[clave]
            if not _numero(v) or not 0 < v <= tope:
                raise AgentConfigError(
                    f"{donde}.{clave}={_muestra(v)} no es válido; "
                    f"tiene que ser un número > 0 y <= {tope:g}"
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


def merge_budgets(
    spec: Budgets | None,
    override: Budgets | dict | None,
    *,
    allow_on_exceed_override: bool = False,
) -> Budgets | None:
    """Techos efectivos: `min` por límite numérico y el `on_exceed` más estricto
    (`summarize` < `stop_gracefully` < `fail`). Un override nunca afloja lo que dice
    el YAML, y el YAML nunca afloja lo que dice el override.

    `allow_on_exceed_override=True` deja que el `on_exceed` declarado por el override
    pise al del YAML. Es sólo para código Python de confianza (el control plane),
    nunca para algo que llegó en un request.
    """
    ov = parse_budgets(override, source=CLAVE_BUDGETS_OVERRIDE) if override is not None else None
    if spec is None:
        return ov
    if ov is None:
        return spec
    # Un `budgets: {}` no declara nada que se pueda aflojar.
    if not spec.active and not spec.on_exceed_explicit:
        return ov
    limites: dict[str, Any] = {}
    for clave in LIMIT_KEYS:
        a, b = getattr(spec, clave), getattr(ov, clave)
        limites[clave] = a if b is None else b if a is None else min(a, b)
    on_exceed, explicito = spec.on_exceed, spec.on_exceed_explicit
    if ov.on_exceed_explicit:
        on_exceed = (
            ov.on_exceed
            if allow_on_exceed_override
            else _mas_estricto(spec.on_exceed, ov.on_exceed)
        )
        explicito = True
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
    """Consumo de UNA corrida contra sus presupuestos efectivos.

    `descendientes` devuelve lo gastado por sus sub-agentes (terminados y en vuelo),
    `al_gastar` publica cada llamada propia para los de arriba y `padre` es el
    tracker de quien la llamó: su techo se chequea en vivo, así dos sub-agentes
    concurrentes ven el gasto del otro.
    """

    def __init__(
        self,
        budgets: Budgets,
        *,
        clock=time.monotonic,
        descendientes: Callable[[], tuple[int, float]] | None = None,
        al_gastar: Callable[[int, float], None] | None = None,
        padre: BudgetTracker | None = None,
    ):
        self.budgets = budgets
        self.padre = padre
        self._descendientes = descendientes
        self._al_gastar = al_gastar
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
        tokens = 0
        if isinstance(usage, dict):
            tokens = _non_neg_int(usage.get("input_tokens")) + _non_neg_int(
                usage.get("output_tokens")
            )
        costo = _non_neg_float(cost)
        self.tokens += tokens
        self.cost_usd += costo
        if self._al_gastar is not None:
            self._al_gastar(tokens, costo)

    def total(self) -> tuple[int, float]:
        """(tokens, costo) propios más los de los sub-agentes."""
        tokens, costo = self._descendientes() if self._descendientes else (0, 0.0)
        return self.tokens + tokens, self.cost_usd + costo

    def used(self) -> dict:
        tokens, costo = self.total()
        return {
            "tokens": tokens,
            "cost_usd": round(costo, 6),
            "duration_s": round(self.elapsed, 3),
            "llm_calls": self.llm_calls,
        }

    def headroom(self) -> Budgets:
        """El techo que hereda un sub-agente: lo que queda de tokens y costo (propio o
        de más arriba, lo que sea menor) y el `on_exceed` más estricto. Con algo
        agotado no hay `summarize`: sería una llamada fuera del techo del padre.
        El tiempo no se hereda: el plazo del padre ya cancela al hijo."""
        b = self.budgets
        tokens, costo = self.total()
        max_tokens = None if b.max_tokens is None else max(0, b.max_tokens - tokens)
        max_cost = None if b.max_cost_usd is None else max(0.0, b.max_cost_usd - costo)
        on_exceed = b.on_exceed
        if self.padre is not None:
            arriba = self.padre.headroom()
            max_tokens = min(
                (v for v in (max_tokens, arriba.max_tokens) if v is not None), default=None
            )
            max_cost = min(
                (v for v in (max_cost, arriba.max_cost_usd) if v is not None), default=None
            )
            on_exceed = _mas_estricto(on_exceed, arriba.on_exceed)
        if on_exceed == "summarize" and (max_tokens == 0 or max_cost == 0):
            on_exceed = DEFAULT_ON_EXCEED
        return Budgets(
            max_tokens=max_tokens,
            max_cost_usd=max_cost,
            on_exceed=on_exceed,
            on_exceed_explicit=True,
        )

    def check(self, check_duration: bool = True) -> LoopSignal | None:
        """La primera señal de presupuesto excedido, propio o heredado, o None.
        Tokens y costo se chequean antes de gastar (la llamada que cruza el límite
        se completa)."""
        b = self.budgets
        tokens, cost = self.total()
        if check_duration and b.max_duration_s is not None and self.elapsed >= b.max_duration_s:
            return self._signal("max_duration_s", b.max_duration_s, round(self.elapsed, 3), "s")
        if b.max_tokens is not None and tokens >= b.max_tokens:
            return self._signal("max_tokens", b.max_tokens, tokens, "tokens")
        if b.max_cost_usd is not None and cost >= b.max_cost_usd:
            return self._signal("max_cost_usd", b.max_cost_usd, round(cost, 6), "USD")
        if self.padre is not None:
            senal = self.padre.check(check_duration=False)
            if senal is not None:
                senal.metadata.update(inherited=True, llm_calls=self.llm_calls)
                return senal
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

    def usage_attributes(self) -> dict:
        b = self.budgets
        tokens, costo = self.total()
        attrs: dict[str, Any] = {
            "budget.tokens_used": tokens,
            "budget.cost_usd": round(costo, 6),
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


#: El tracker de la corrida con presupuesto en curso: de él hereda un sub-agente.
inherited_budget: ContextVar[BudgetTracker | None] = ContextVar("_inherited_budget", default=None)
