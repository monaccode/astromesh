"""ShockfrontProvider: la fuente `shockfront` (alias del catálogo por /managed/v1)."""

import json

import httpx
import pytest
import respx

from astromesh.errors import ModelProviderError, ProviderBlockedError
from astromesh.providers.shockfront import ShockfrontProvider

BASE = "https://edge.test/managed/v1"
URL = BASE + "/chat/completions"
KEY = "sf_live_test"
MESSAGES = [{"role": "user", "content": "hola"}]
OK = {
    "id": "chatcmpl-1",
    "object": "chat.completion",
    "model": "gpt-4o-mini",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
}


def blocked_body(code):
    return {
        "error": {
            "type": "shockfront_blocked",
            "code": code,
            "message": f"Request blocked by policy ({code})",
        }
    }


def _provider(**extra):
    return ShockfrontProvider(
        {"base_url": BASE, "model": "soporte-rapido", "api_key": KEY, **extra}
    )


def _sse(*frames):
    return "".join(f"data: {f if isinstance(f, str) else json.dumps(f)}\n\n" for f in frames)


def _content(text):
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "model": "soporte-rapido",
        "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}],
    }


def _marker(marker_id, choices=None):
    return {
        "id": marker_id,
        "object": "chat.completion.chunk",
        "model": "soporte-rapido",
        "choices": (
            [{"index": 0, "delta": {}, "finish_reason": "content_filter"}]
            if choices is None
            else choices
        ),
    }


async def _drain(provider, seen):
    """Collect chunks into `seen` until the stream ends or raises."""
    # One by one on purpose: a comprehension would drop the chunks yielded before the error.
    async for c in provider.stream(MESSAGES):
        seen.append(c)


def _no_key(exc):
    assert KEY not in f"{exc} {exc.hint}"


@respx.mock
async def test_sends_both_auth_headers_and_alias():
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    p = ShockfrontProvider({"base_url": BASE, "model": "soporte-rapido", "api_key": KEY})
    r = await p.complete(MESSAGES)
    req = route.calls.last.request
    assert req.headers["x-shockfront-key"] == KEY
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert "x-shockfront-session" not in req.headers
    assert json.loads(req.content)["model"] == "soporte-rapido"
    assert r.provider == "shockfront"
    assert r.cost == 0.0
    # The response reports the alias the agent asked for, not the edge's target model.
    assert r.model == "soporte-rapido"
    assert KEY not in repr(p)


@respx.mock
async def test_zero_arg_tool_call_is_normalized():
    body = {
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_req1_0",
                            "type": "function",
                            "function": {"name": "now", "arguments": "{}"},
                        }
                    ],
                },
            }
        ],
        "usage": {},
    }
    respx.post(URL).mock(return_value=httpx.Response(200, json=body))
    r = await _provider().complete(MESSAGES)
    assert r.tool_calls == [{"id": "call_req1_0", "name": "now", "arguments": {}}]


def test_defaults(monkeypatch):
    monkeypatch.setenv("SHOCKFRONT_KEY", "k")
    p = ShockfrontProvider({"model": "a"})
    assert p.base_url == "https://gw.shockfront.ai/managed/v1"
    assert p.api_key_env == "SHOCKFRONT_KEY"
    assert p.api_key == "k"
    assert p.estimated_cost("a", 10_000, 10_000) == 0.0
    assert p.estimated_cost("default", 1000, 1000, cached_tokens=500) == 0.0
    assert p.supports_tools() is True
    assert p.supports_vision() is True


@pytest.mark.parametrize("config", [{}, {"model": ""}, {"model": "   "}, {"model": None}])
def test_missing_model_raises(config):
    with pytest.raises(ModelProviderError) as exc:
        ShockfrontProvider({"api_key": KEY, **config})
    assert exc.value.code == "model_provider_invalid_model"
    assert "gpt-4o" not in str(exc.value)
    _no_key(exc.value)


def test_none_config_raises_missing_model():
    with pytest.raises(ModelProviderError) as exc:
        ShockfrontProvider(None)
    assert exc.value.code == "model_provider_invalid_model"


@respx.mock
async def test_missing_key_raises_before_any_request(monkeypatch):
    monkeypatch.delenv("SHOCKFRONT_KEY", raising=False)
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=OK))
    p = ShockfrontProvider({"base_url": BASE, "model": "a"})
    with pytest.raises(ModelProviderError) as exc:
        await p.complete(MESSAGES)
    assert exc.value.code == "model_missing_api_key"
    assert "SHOCKFRONT_KEY" in exc.value.hint
    assert not route.called


def test_headers_rejected():
    with pytest.raises(ModelProviderError) as exc:
        ShockfrontProvider({"model": "a", "api_key": "k", "headers": {"X-Shockfront-Key": "other"}})
    assert exc.value.code == "model_provider_invalid_headers"
    assert "other" not in f"{exc.value} {exc.value.hint}"


@respx.mock
async def test_blocked_body_raises_provider_blocked():
    respx.post(URL).mock(return_value=httpx.Response(403, json=blocked_body("pii.input")))
    with pytest.raises(ProviderBlockedError) as exc:
        await _provider().complete(MESSAGES)
    assert exc.value.code == "model_provider_blocked"
    assert exc.value.rule == "pii.input"
    assert "pii.input" in str(exc.value)
    assert "soporte-rapido" in str(exc.value)
    assert "fallback" in exc.value.hint
    _no_key(exc.value)


@respx.mock
async def test_policy_unavailable_is_a_block():
    # Fail closed on purpose: no bundle must not mean "fall over to a direct source".
    respx.post(URL).mock(
        return_value=httpx.Response(403, json=blocked_body("edge.policy_unavailable"))
    )
    with pytest.raises(ProviderBlockedError) as exc:
        await _provider().complete(MESSAGES)
    assert exc.value.rule == "edge.policy_unavailable"
    _no_key(exc.value)


@respx.mock
async def test_blocked_before_stream_raises_provider_blocked():
    respx.post(URL).mock(return_value=httpx.Response(403, json=blocked_body("pii.input")))
    with pytest.raises(ProviderBlockedError) as exc:
        [c async for c in _provider().stream(MESSAGES)]
    assert exc.value.rule == "pii.input"
    _no_key(exc.value)


@respx.mock
async def test_mid_stream_cut_raises_provider_blocked():
    body = _sse(_content("hola"), _marker("shockfront-cut"), "[DONE]")
    respx.post(URL).mock(return_value=httpx.Response(200, text=body))
    seen = []
    with pytest.raises(ProviderBlockedError) as exc:
        await _drain(_provider(), seen)
    assert exc.value.rule is None
    assert exc.value.code == "model_provider_blocked"
    assert [c.content for c in seen] == ["hola"]
    assert not any(c.done for c in seen)
    _no_key(exc.value)


@respx.mock
async def test_mid_stream_cut_with_empty_choices_is_still_a_block():
    # F3: the check runs before choices[0] is read.
    body = _sse(_content("hola"), _marker("shockfront-cut", choices=[]), "[DONE]")
    respx.post(URL).mock(return_value=httpx.Response(200, text=body))
    with pytest.raises(ProviderBlockedError) as exc:
        [c async for c in _provider().stream(MESSAGES)]
    assert exc.value.rule is None


@pytest.mark.parametrize("choices", [None, []])
@respx.mock
async def test_mid_stream_upstream_error_is_a_plain_error(choices):
    # F1: a provider failure mid-stream is not a block; the router may fail over.
    body = _sse(_content("hola"), _marker("shockfront-upstream-error", choices), "[DONE]")
    respx.post(URL).mock(return_value=httpx.Response(200, text=body))
    seen = []
    with pytest.raises(ModelProviderError) as exc:
        await _drain(_provider(), seen)
    assert not isinstance(exc.value, ProviderBlockedError)
    assert exc.value.code == "model_provider_stream_error"
    assert exc.value.hint
    assert [c.content for c in seen] == ["hola"]
    assert not any(c.done for c in seen)
    _no_key(exc.value)


@respx.mock
async def test_stream_ok():
    body = _sse(_content("ho"), _content("la"), "[DONE]")
    respx.post(URL).mock(return_value=httpx.Response(200, text=body))
    chunks = [c async for c in _provider().stream(MESSAGES)]
    assert "".join(c.content for c in chunks) == "hola"
    assert chunks[-1].done
    assert all(c.provider == "shockfront" for c in chunks)


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (403, "<html>Cloudflare</html>"),  # not JSON
        (403, {"error": {"type": "invalid_request_error", "message": "nope"}}),  # upstream 403
        (403, {"error": {"type": "shockfront_error", "code": "edge.bad_request", "message": "x"}}),
        (500, blocked_body("pii.input")),  # blocked type but not 403: a block is 403 only
        (403, {"error": "blocked"}),  # error is not an object
        (403, ["not", "a", "dict"]),
    ],
)
@respx.mock
async def test_non_block_errors_stay_plain(status, body):
    resp = (
        httpx.Response(status, text=body)
        if isinstance(body, str)
        else httpx.Response(status, json=body)
    )
    respx.post(URL).mock(return_value=resp)
    with pytest.raises(ModelProviderError) as exc:
        await _provider().complete(MESSAGES)
    assert not isinstance(exc.value, ProviderBlockedError)
    assert exc.value.code == "model_provider_http_error"
    _no_key(exc.value)


@pytest.mark.parametrize(
    ("status", "code", "hint_word"),
    [
        (404, "managed.unknown_model", "grant"),
        (503, "managed.routes_unavailable", "routes"),
        (502, "managed.credential_missing", "Provider keys"),
        (502, "managed.credential_rejected", "Provider keys"),
        (502, "managed.upstream_exhausted", "target"),
        (401, "edge.unauthorized", "SHOCKFRONT_KEY"),
    ],
)
@respx.mock
async def test_shockfront_errors_get_a_hint(status, code, hint_word):
    body = {
        "error": {"type": "shockfront_error", "code": code, "message": f"Request rejected ({code})"}
    }
    respx.post(URL).mock(return_value=httpx.Response(status, json=body))
    with pytest.raises(ModelProviderError) as exc:
        await _provider().complete(MESSAGES)
    assert not isinstance(exc.value, ProviderBlockedError)
    assert exc.value.code == "model_provider_http_error"
    assert code in str(exc.value)
    assert str(status) in str(exc.value)
    assert hint_word in exc.value.hint
    _no_key(exc.value)


@respx.mock
async def test_credential_rejected_hint_says_replace_the_stored_key():
    body = {
        "error": {
            "type": "shockfront_error",
            "code": "managed.credential_rejected",
            "message": "Request rejected (managed.credential_rejected)",
        }
    }
    respx.post(URL).mock(return_value=httpx.Response(502, json=body))
    with pytest.raises(ModelProviderError) as exc:
        await _provider().complete(MESSAGES)
    assert "refused" in exc.value.hint
    assert "replace" in exc.value.hint


@respx.mock
async def test_unknown_shockfront_code_uses_base_hint():
    body = {"error": {"type": "shockfront_error", "code": "edge.rate_limited", "message": "slow"}}
    respx.post(URL).mock(return_value=httpx.Response(429, json=body))
    with pytest.raises(ModelProviderError) as exc:
        await _provider().complete(MESSAGES)
    assert "edge.rate_limited" in str(exc.value)
    assert BASE in exc.value.hint


@respx.mock
async def test_unsupported_parameter_names_param():
    body = {
        "error": {
            "type": "shockfront_error",
            "code": "managed.unsupported_parameter",
            "message": "Request rejected (managed.unsupported_parameter)",
            "param": "response_format",
        }
    }
    respx.post(URL).mock(return_value=httpx.Response(400, json=body))
    with pytest.raises(ModelProviderError) as exc:
        await _provider().complete(MESSAGES)
    assert "response_format" in str(exc.value)
    assert "response_format" in exc.value.hint


@respx.mock
async def test_health_check_uses_models_list():
    route = respx.get(BASE + "/models").mock(
        return_value=httpx.Response(
            200, json={"object": "list", "data": [{"id": "soporte-rapido", "object": "model"}]}
        )
    )
    assert await _provider().health_check() is True
    assert route.calls.last.request.headers["x-shockfront-key"] == KEY


class _BrokenStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        raise httpx.ReadError("connection reset")
        yield b""  # pragma: no cover

    async def aclose(self):
        pass


RID = {"x-shockfront-request-id": "req-123"}


@pytest.mark.parametrize(
    "make",
    [
        lambda: httpx.Response(403, headers=RID, text="<html>not json</html>"),
        lambda: httpx.Response(403, headers=RID, content=b"\xff\xfe\xfa"),
    ],
    ids=["not-json", "undecodable"],
)
@respx.mock
async def test_unparseable_403_from_the_edge_fails_closed(make):
    respx.post(URL).mock(return_value=make())
    with pytest.raises(ProviderBlockedError) as exc:
        await _provider().complete(MESSAGES)
    assert exc.value.rule is None
    assert "req-123" in exc.value.hint
    _no_key(exc.value)


@pytest.mark.parametrize(
    "make",
    [
        lambda: httpx.Response(403, headers=RID, text="gateway says no"),
        # On the stream path the body is read inside _raise_for_status, so a read error lands there.
        lambda: httpx.Response(403, headers=RID, stream=_BrokenStream()),
    ],
    ids=["not-json", "unreadable"],
)
@respx.mock
async def test_unparseable_403_from_the_edge_fails_closed_on_stream(make):
    respx.post(URL).mock(return_value=make())
    with pytest.raises(ProviderBlockedError) as exc:
        [c async for c in _provider().stream(MESSAGES)]
    assert exc.value.rule is None


@respx.mock
async def test_unparseable_403_without_the_edge_header_stays_plain():
    respx.post(URL).mock(return_value=httpx.Response(403, text="<html>Cloudflare</html>"))
    with pytest.raises(ModelProviderError) as exc:
        await _provider().complete(MESSAGES)
    assert not isinstance(exc.value, ProviderBlockedError)
    assert exc.value.code == "model_provider_http_error"


@respx.mock
async def test_parsed_non_block_403_with_the_edge_header_stays_plain():
    body = {"error": {"type": "invalid_request_error", "message": "nope"}}
    respx.post(URL).mock(return_value=httpx.Response(403, headers=RID, json=body))
    with pytest.raises(ModelProviderError) as exc:
        await _provider().complete(MESSAGES)
    assert not isinstance(exc.value, ProviderBlockedError)
