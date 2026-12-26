"""Environment parsing for observability config.

Kept separate so both config builders (TelemetryConfig, MetricsConfig) share one
definition of "is OTLP export enabled by the environment", and every place that
retains text of a run shares one definition of "are traces on".
"""

import os

OTLP_ENABLED_ENV = "ASTROMESH_OTLP_ENABLED"
TRACES_ENV = "ASTROMESH_TRACES"
_TRUTHY = {"1", "true", "yes"}
_TRACES_ON = _TRUTHY | {"on", ""}  # empty counts as unset
_TRACES_OFF = {"0", "false", "no", "off"}


def otlp_enabled_from_env() -> bool:
    """True when ASTROMESH_OTLP_ENABLED is set to a truthy value (1/true/yes)."""
    return os.environ.get(OTLP_ENABLED_ENV, "").strip().lower() in _TRUTHY


def _traces_value() -> str:
    return os.environ.get(TRACES_ENV, "").strip().lower()


def traces_enabled_from_env() -> bool:
    """False when ASTROMESH_TRACES is set to anything but an "on" value.

    An unrecognised value counts as off: whoever set the variable was probably trying to
    stop retaining text, so a typo must not keep it. `setup_observability()` warns.
    """
    return _traces_value() in _TRACES_ON


def traces_env_is_recognised() -> bool:
    """False when ASTROMESH_TRACES holds a value that is neither "on" nor "off"."""
    return _traces_value() in _TRACES_ON | _TRACES_OFF
