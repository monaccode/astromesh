import logging
import re

import pytest

from astromesh.errors import (
    AgentConfigError,
    ModelProviderError,
    SharedMemoryAuthError,
    SharedMemoryError,
    SharedMemoryInvalidContentError,
    SharedMemoryNotFoundError,
    SharedMemoryNotGrantedError,
    SharedMemoryQuotaError,
    SharedMemoryRejectedError,
    SharedMemoryUnavailableError,
    SharedMemoryUnknownTypeError,
)
from astromesh.memory.shared.config import SHARED_KEYS, SharedReadEntry, parse_shared_config


def test_errors_hierarchy_and_payload():
    assert issubclass(SharedMemoryError, RuntimeError)
    assert not issubclass(SharedMemoryError, ValueError)
    assert not issubclass(SharedMemoryError, ModelProviderError)
    e = SharedMemoryUnavailableError("Shockfront memory unavailable", code="memory.timeout")
    assert e.reason == "memory.timeout"
    assert e.payload() == {
        "error": "shared_memory_unavailable",
        "message": "Shockfront memory unavailable",
        "reason": "memory.timeout",
    }


def test_unavailable_accepts_reason_keyword():
    e = SharedMemoryUnavailableError("x", reason="memory.transport")
    assert e.reason == "memory.transport"
    assert e.code == "memory.transport"
    d = SharedMemoryUnavailableError("x")
    assert (d.code, d.reason, d.status) == ("memory.unavailable", "memory.unavailable", 503)


@pytest.mark.parametrize(
    ("cls", "code", "status"),
    [
        (SharedMemoryUnknownTypeError, "memory.unknown_type", 404),
        (SharedMemoryNotGrantedError, "memory.not_granted", 403),
        (SharedMemoryInvalidContentError, "memory.invalid_content", 400),
        (SharedMemoryRejectedError, "memory.rejected", 422),
        (SharedMemoryQuotaError, "memory.quota_exceeded", 429),
        (SharedMemoryNotFoundError, "memory.not_found", 404),
        (SharedMemoryAuthError, "edge.unauthorized", 401),
        (SharedMemoryUnavailableError, "memory.unavailable", 503),
    ],
)
def test_error_codes_and_status(cls, code, status):
    e = cls("m")
    assert (e.code, e.status) == (code, status)
    assert isinstance(e, SharedMemoryError)


def test_rejected_carries_rule_and_auth_overrides_code():
    assert SharedMemoryRejectedError("m", rule="pii").rule == "pii"
    assert SharedMemoryRejectedError("m").rule is None
    e = SharedMemoryAuthError("m", code="memory.missing_api_key")
    assert e.code == "memory.missing_api_key"


def test_parse_defaults():
    c = parse_shared_config("soporte", {"source": "shockfront"})
    assert (c.endpoint, c.api_key_env, c.read, c.remember_tool, c.on_unavailable, c.timeout) == (
        "https://gw.shockfront.ai/memory/v1",
        "SHOCKFRONT_KEY",
        (),
        False,
        "open",
        10.0,
    )


def test_parse_full_m7_example():
    c = parse_shared_config(
        "a",
        {
            "source": "shockfront",
            "endpoint": "https://gw.shockfront.ai/memory/v1/",
            "api_key_env": "SHOCKFRONT_KEY",
            "subject_from": "user_id",
            "subject_hmac_key_env": "SHOCKFRONT_SUBJECT_KEY",
            "read": [{"type": "preferencia-cliente", "top_k": 5}],
            "remember_tool": True,
            "on_unavailable": "open",
            "timeout": 10,
        },
    )
    assert c.read == (SharedReadEntry("preferencia-cliente", 5),)
    assert c.subject_from == "user_id"
    assert c.remember_tool is True
    assert c.subject_hmac_key_env == "SHOCKFRONT_SUBJECT_KEY"
    assert c.endpoint == "https://gw.shockfront.ai/memory/v1"
    assert c.timeout == 10.0


def test_parse_absent_is_none():
    assert parse_shared_config("a", None) is None


S = {"source": "shockfront"}


@pytest.mark.parametrize(
    ("raw", "needle"),
    [
        ({**S, "headers": {}}, "headers"),
        ({**S, "api_key": "sf_x"}, "api_key"),
        ({"source": "redis"}, "shockfront"),
        ({}, "source"),
        ("shockfront", "memory.shared"),
        ({**S, "read": [{"type": "a", "limit": 3}]}, "limit"),
        ({**S, "read": [{"type": "Mayus"}]}, "Mayus"),
        ({**S, "read": [{"type": "a", "top_k": 0}]}, "top_k"),
        ({**S, "read": [{"type": "a", "top_k": 21}]}, "top_k"),
        ({**S, "read": [{"type": "a", "top_k": True}]}, "top_k"),
        ({**S, "read": [{"type": "a"}, {"type": "a"}]}, "duplicate"),
        ({**S, "read": [{"type": f"t{i}"} for i in range(9)]}, "8"),
        ({**S, "on_unavailable": "fail"}, "on_unavailable"),
        ({**S, "timeout": 0}, "timeout"),
        ({**S, "timeout": True}, "timeout"),
        ({**S, "remember_tool": "yes-please"}, "remember_tool"),
        ({**S, "subject_from": "_nexus_run_token"}, "subject_from"),
        ({**S, "endpoint": "gw.shockfront.ai"}, "endpoint"),
    ],
)
def test_parse_refuses(raw, needle):
    with pytest.raises(AgentConfigError, match=re.escape(needle)) as ei:
        parse_shared_config("soporte", raw)
    assert str(ei.value).startswith("agent soporte: memory.shared")


def test_nothing_to_do_warns(caplog):
    with caplog.at_level(logging.WARNING):
        c = parse_shared_config("soporte", {"source": "shockfront"})
    assert c is not None
    assert any(r.levelno == logging.WARNING and "soporte" in r.getMessage() for r in caplog.records)
    assert "only rules are read" in caplog.text
    assert "do nothing" not in caplog.text


def _http_warnings(caplog):
    return [r for r in caplog.records if "unencrypted" in r.getMessage()]


@pytest.mark.parametrize(
    "endpoint",
    ["http://edge.example.com/memory/v1", "http://10.0.0.5:8080/memory/v1", "http://[::2]/m"],
)
def test_plain_http_endpoint_off_host_warns(caplog, endpoint):
    with caplog.at_level(logging.WARNING):
        parse_shared_config("soporte", {"source": "shockfront", "endpoint": endpoint, "read": []})
    (rec,) = _http_warnings(caplog)
    assert "soporte" in rec.getMessage()
    assert "sf_" not in rec.getMessage()


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://edge.example.com/memory/v1",
        "http://localhost:8787/memory/v1",
        "http://127.0.0.1/memory/v1",
        "http://[::1]:8787/memory/v1",
        "http://LOCALHOST/memory/v1",
    ],
)
def test_https_or_local_endpoint_does_not_warn(caplog, endpoint):
    with caplog.at_level(logging.WARNING):
        parse_shared_config("soporte", {"source": "shockfront", "endpoint": endpoint})
    assert _http_warnings(caplog) == []


@pytest.mark.parametrize(
    "extra", [{"extract": {"types": ["a"]}}, {"extract": None}, {"extract": {}}]
)
def test_extract_reserved(extra):
    with pytest.raises(AgentConfigError, match="available in a later release") as ei:
        parse_shared_config("soporte", {"source": "shockfront", **extra})
    assert "extract" in str(ei.value)
    assert "soporte" in str(ei.value)
    with pytest.raises(AgentConfigError, match="extract"):
        parse_shared_config("soporte", {"source": "shockfront", "extract": {}, "nope": 1})
    assert "extract" not in SHARED_KEYS
