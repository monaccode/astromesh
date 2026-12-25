"""Wires OTLP export.

The only module that knows how TelemetryManager, MetricsManager and the trace collector fit
together. Without it, all three exist but are never constructed and nothing is exported.

Imports are done lazily inside the functions: `astromesh.api.routes.traces` pulls in FastAPI,
and the runtime must not take that at import time (the engine already imports it lazily).
"""

from __future__ import annotations

import logging
import os

from astromesh.observability.env import (
    TRACES_ENV,
    traces_enabled_from_env,
    traces_env_is_recognised,
)

logger = logging.getLogger(__name__)

_wired = False


def setup_observability(observability: dict | None = None) -> bool:
    """Wire OTLP export when enabled. Idempotent; safe to call more than once.

    Returns True when export is wired, False when OTLP is disabled — in which case nothing is
    touched: the in-memory InternalCollector and a None metrics manager remain in place.
    """
    global _wired
    if _wired:
        return True

    if not traces_env_is_recognised():
        logger.warning(
            "%s=%r is not a recognised value (use on or off); run traces are off",
            TRACES_ENV,
            os.environ.get(TRACES_ENV),
        )
    elif not traces_enabled_from_env():
        logger.info("run traces are off (%s)", TRACES_ENV)

    # Phase 1: resolve config. A malformed spec.observability must not kill the runtime, and
    # nothing has been mutated yet — so return without rolling anything back.
    try:
        from astromesh.observability.telemetry import TelemetryConfig, TelemetryManager

        tcfg = TelemetryConfig.from_env_and_dict(observability or {})
    except Exception:
        logger.warning("invalid observability config; OTLP export disabled", exc_info=True)
        return False

    if not tcfg.enabled:
        return False

    # Phase 2: mutate globals. All-or-nothing: on failure roll back to the clean default.
    try:
        from astromesh.api.routes.traces import set_collector
        from astromesh.observability.collector import OTLPCollector
        from astromesh.observability.metrics_export import (
            MetricsConfig,
            MetricsManager,
            set_manager,
        )

        telemetry = TelemetryManager(tcfg)
        telemetry.setup()
        # OTLPCollector subclasses InternalCollector: GET /v1/traces keeps working, and spans are
        # additionally forwarded to OpenTelemetry.
        set_collector(OTLPCollector(telemetry_manager=telemetry))

        mcfg = MetricsConfig.from_env_and_dict(observability or {})
        metrics = MetricsManager(endpoint=mcfg.endpoint, enabled=mcfg.enabled)
        metrics.setup()
        set_manager(metrics)
    except Exception:
        # Observability must never take down the runtime: bootstrap() calls this first.
        logger.warning("OTLP export wiring failed; keeping the in-memory collector", exc_info=True)
        reset_observability()
        return False

    _wired = True
    logger.info(
        "OTLP export enabled — traces=%s metrics=%s",
        tcfg.otlp_endpoint if traces_enabled_from_env() else "off",
        mcfg.endpoint,
    )
    return True


def reset_observability() -> None:
    """Reset astromesh's own observability globals — collector, metrics manager, `_wired` flag.

    Wiring is process-global; tests use this to keep it from leaking between them. This does
    NOT undo everything `setup_observability()` did: OpenTelemetry's global TracerProvider is
    set-once (`trace.set_tracer_provider()` is a no-op after the first call), so once wired,
    the process keeps that provider — and its live BatchSpanProcessor thread — installed for
    good. Only astromesh's own collector/manager globals are reset here.
    """
    global _wired

    from astromesh.api.routes.traces import set_collector
    from astromesh.observability.collector import InternalCollector
    from astromesh.observability.metrics_export import set_manager

    set_collector(InternalCollector())
    set_manager(None)
    _wired = False
