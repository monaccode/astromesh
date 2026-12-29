"""El uso de los sub-agentes (tools `type: agent`) de un run raíz.

Un acumulador por run raíz: lo crea el `Agent.run` que no recibe uno y viaja
hacia abajo por el `context` de `tool_fn` (clave `CLAVE_USO_SUBAGENTES`) y la
rama AGENT de `ToolRegistry.execute`. No es global: dos runs concurrentes tienen
cada uno el suyo.

Cada sub-agente, al terminar (bien, bloqueado o con error: se registra en el
`finally` de `Agent.run`), deja acá el dict de SU trace — sólo sus spans, sin
los de sus propios hijos, que se registran solos. Así la lista es plana y nada
se cuenta dos veces. El run raíz la expone como `trace["subagentes"]`, y
`usage_from_trace` suma esos spans: el `usage` / `usage.by_model` que leen REST,
el `done` del WS y Nexus incluye a los sub-agentes a cualquier profundidad.

`linaje` son los `run_id` de los ancestros de cada registro: un run intermedio
cuenta para su `cost_limit` sólo lo que gastó SU subárbol, aunque un hermano
esté corriendo en paralelo bajo el mismo raíz.
"""

import itertools
from collections.abc import Callable

from astromesh.runtime.budgets import _non_neg_float, _non_neg_int

CLAVE_USO_SUBAGENTES = "_uso_subagentes"


class UsoSubagentes:
    def __init__(self) -> None:
        self.trazas: list[dict] = []
        self._linajes: list[tuple[str, ...]] = []
        self._usos: list[tuple[int, float]] = []
        self._en_vuelo: dict[str, tuple[tuple[str, ...], int, float]] = {}

    def anotar(self, run_id: str, linaje: tuple[str, ...], tokens: int, costo: float) -> None:
        """Gasto de una llamada de un sub-agente todavía en vuelo, para presupuestos."""
        _, t, c = self._en_vuelo.get(run_id, (linaje, 0, 0.0))
        self._en_vuelo[run_id] = (linaje, t + _non_neg_int(tokens), c + _non_neg_float(costo))

    def registrar(self, linaje: tuple[str, ...], traza: dict, run_id: str | None = None) -> None:
        """La traza de un sub-agente que terminó; reemplaza lo anotado en vuelo."""
        self._en_vuelo.pop(run_id, None)
        tokens, costo = 0, 0.0
        for attrs in _atributos(traza):
            tokens += _non_neg_int(attrs.get("input_tokens")) + _non_neg_int(
                attrs.get("output_tokens")
            )
            # Un span puede traer `cost` sin `usage`: el costo cuenta igual.
            costo += _non_neg_float(attrs.get("cost"))
        self.trazas.append(traza)
        self._linajes.append(linaje)
        self._usos.append((tokens, costo))

    def tokens_bajo(self, run_id: str, tokens_of: Callable[[dict], int]) -> int:
        """Tokens de las llamadas al modelo de los descendientes de `run_id`,
        contados con la regla del que pregunta (`GuardrailsEngine.tokens_of`)."""
        total = 0
        for linaje, traza in zip(self._linajes, self.trazas, strict=True):
            if run_id not in linaje:
                continue
            for attrs in _atributos(traza):
                if "input_tokens" not in attrs:
                    continue
                total += tokens_of(
                    {
                        "input_tokens": _non_neg_int(attrs.get("input_tokens")),
                        "output_tokens": _non_neg_int(attrs.get("output_tokens")),
                    }
                )
        return total

    def uso_bajo(self, run_id: str) -> tuple[int, float]:
        """(tokens input+output, costo USD) de los descendientes de `run_id`,
        terminados y en vuelo, para los presupuestos de spec.budgets."""
        tokens, costo = 0, 0.0
        terminados = zip(self._linajes, self._usos, strict=True)
        en_vuelo = ((linaje, (t, c)) for linaje, t, c in self._en_vuelo.values())
        for linaje, (t, c) in itertools.chain(terminados, en_vuelo):
            if run_id in linaje:
                tokens += t
                costo += c
        return tokens, costo


def _atributos(traza: dict):
    for span in traza.get("spans", []):
        attrs = span.get("attributes", {}) if isinstance(span, dict) else {}
        if isinstance(attrs, dict):
            yield attrs
