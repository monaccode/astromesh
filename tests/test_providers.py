"""Tests for all 6 Astromesh provider adapters."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from astromesh.errors import ModelProviderError
from astromesh.providers.base import CompletionResponse
from astromesh.providers.hf_tgi_provider import HFTGIProvider
from astromesh.providers.llamacpp_provider import LlamaCppProvider
from astromesh.providers.ollama_provider import OllamaProvider
from astromesh.providers.onnx_provider import ONNXProvider
from astromesh.providers.openai_compat import (
    CACHE_INPUT_PRICING,
    PRICING,
    OpenAICompatProvider,
    _normalize_tool_calls,
    _provider_label,
)
from astromesh.providers.vllm_provider import VLLMProvider

# ---------------------------------------------------------------------------
# Helpers — canonical mock responses
# ---------------------------------------------------------------------------

OLLAMA_CHAT_RESPONSE = {
    "message": {"role": "assistant", "content": "Hello from Ollama!"},
    "prompt_eval_count": 10,
    "eval_count": 20,
}

OPENAI_CHAT_RESPONSE = {
    "id": "chatcmpl-test",
    "object": "chat.completion",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "Hello from OpenAI!"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 15, "completion_tokens": 25, "total_tokens": 40},
}

MESSAGES = [{"role": "user", "content": "Hi"}]


# ===================================================================
# Ollama
# ===================================================================


@respx.mock
async def test_ollama_complete():
    respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(200, json=OLLAMA_CHAT_RESPONSE)
    )

    provider = OllamaProvider({"base_url": "http://localhost:11434", "model": "llama3"})
    result = await provider.complete(MESSAGES)

    assert isinstance(result, CompletionResponse)
    assert result.content == "Hello from Ollama!"
    assert result.provider == "ollama"
    assert result.usage["input_tokens"] == 10
    assert result.usage["output_tokens"] == 20
    assert result.cost == 0.0


# Ollama's native tool_calls, as /api/chat really sends them (Ollama 0.40).
_OLLAMA_RAW_TOOL_CALLS = [
    {
        "id": "call_tgcpo4al",
        "function": {"index": 0, "name": "read_file", "arguments": {"path": "a.txt"}},
    }
]
_OPENAI_SHAPE_TOOL_CALLS = [
    {
        "id": "call_tgcpo4al",
        "type": "function",
        "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'},
    }
]


@respx.mock
async def test_ollama_complete_normalizes_tool_calls_like_openai_compat():
    """The patterns read tc["name"]; Ollama's raw shape crashed ReAct with KeyError."""
    respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": _OLLAMA_RAW_TOOL_CALLS,
                },
                "done": True,
            },
        )
    )
    provider = OllamaProvider({"base_url": "http://localhost:11434", "model": "llama3"})
    result = await provider.complete(MESSAGES, tools=[])

    assert result.tool_calls == [
        {"id": "call_tgcpo4al", "name": "read_file", "arguments": {"path": "a.txt"}}
    ]
    # Exactly what openai_compat yields for the same call.
    assert result.tool_calls == _normalize_tool_calls(_OPENAI_SHAPE_TOOL_CALLS)


@respx.mock
async def test_ollama_generates_an_id_when_ollama_omits_it():
    raw = [{"function": {"name": "grep", "arguments": {"pattern": "add"}}}] * 2
    respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(
            200, json={"message": {"role": "assistant", "content": "", "tool_calls": raw}}
        )
    )
    provider = OllamaProvider({"base_url": "http://localhost:11434", "model": "llama3"})
    result = await provider.complete(MESSAGES)

    ids = [tc["id"] for tc in result.tool_calls]
    assert all(i.startswith("call_") for i in ids)
    assert len(set(ids)) == 2
    assert [tc["name"] for tc in result.tool_calls] == ["grep", "grep"]


@respx.mock
async def test_ollama_sends_echoed_tool_call_arguments_as_an_object():
    """The patterns echo arguments as a JSON string (OpenAI wire shape); Ollama's
    native API rejects that with a 400, so the second turn of a tool loop failed."""
    route = respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(200, json=OLLAMA_CHAT_RESPONSE)
    )
    provider = OllamaProvider({"base_url": "http://localhost:11434", "model": "llama3"})
    messages = [
        {"role": "user", "content": "read a.txt"},
        {"role": "assistant", "content": "", "tool_calls": _OPENAI_SHAPE_TOOL_CALLS},
        {"role": "tool", "content": "hello", "tool_call_id": "call_tgcpo4al"},
    ]
    await provider.complete(messages)

    sent = json.loads(route.calls.last.request.content)["messages"]
    assert sent[1]["tool_calls"] == [
        {"id": "call_tgcpo4al", "function": {"name": "read_file", "arguments": {"path": "a.txt"}}}
    ]
    assert sent[2] == messages[2]
    # The caller's list is not mutated.
    assert messages[1]["tool_calls"] == _OPENAI_SHAPE_TOOL_CALLS


@respx.mock
async def test_ollama_stream_normalizes_tool_calls_and_sends_tools():
    lines = [
        {
            "message": {"role": "assistant", "content": "", "tool_calls": _OLLAMA_RAW_TOOL_CALLS},
            "done": False,
        },
        {"message": {"role": "assistant", "content": ""}, "done": True, "eval_count": 18},
    ]
    route = respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))
    )
    provider = OllamaProvider({"base_url": "http://localhost:11434", "model": "llama3"})
    tools = [{"type": "function", "function": {"name": "read_file", "parameters": {}}}]
    chunks = [c async for c in provider.stream(MESSAGES, tools=tools)]

    assert chunks[0].tool_calls == [
        {"id": "call_tgcpo4al", "name": "read_file", "arguments": {"path": "a.txt"}}
    ]
    assert chunks[1].tool_calls == []
    assert chunks[1].done is True
    payload = json.loads(route.calls.last.request.content)
    assert payload["tools"][0]["function"]["name"] == "read_file"
    assert payload["stream"] is True


@respx.mock
async def test_ollama_health_check_healthy():
    respx.get("http://localhost:11434/api/tags").mock(
        return_value=httpx.Response(200, json={"models": []})
    )

    provider = OllamaProvider({"base_url": "http://localhost:11434"})
    assert await provider.health_check() is True


@respx.mock
async def test_ollama_health_check_unhealthy():
    respx.get("http://localhost:11434/api/tags").mock(return_value=httpx.Response(500))

    provider = OllamaProvider({"base_url": "http://localhost:11434"})
    assert await provider.health_check() is False


@respx.mock
async def test_ollama_sends_parameters_inside_options():
    """Ollama's native /api/chat takes sampling params in a nested `options`
    object — at the top level they are silently ignored. `max_tokens` is the
    agent schema's name; ollama's ModelOptions calls it `num_predict`."""
    route = respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(200, json=OLLAMA_CHAT_RESPONSE)
    )

    provider = OllamaProvider(
        {
            "base_url": "http://localhost:11434",
            "model": "llama3",
            "parameters": {"temperature": 0.2, "max_tokens": 512, "top_p": 0.9},
        }
    )
    await provider.complete(MESSAGES)

    body = json.loads(route.calls.last.request.content)
    assert body["options"] == {"temperature": 0.2, "num_predict": 512, "top_p": 0.9}
    # and nothing leaked to the top level, where ollama would ignore it
    assert "temperature" not in body
    assert "max_tokens" not in body


@respx.mock
async def test_ollama_call_kwargs_override_configured_parameters():
    route = respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(200, json=OLLAMA_CHAT_RESPONSE)
    )

    provider = OllamaProvider(
        {
            "base_url": "http://localhost:11434",
            "model": "llama3",
            "parameters": {"temperature": 0.2},
        }
    )
    await provider.complete(MESSAGES, temperature=0.9)

    body = json.loads(route.calls.last.request.content)
    assert body["options"]["temperature"] == 0.9


@respx.mock
async def test_ollama_non_sampling_kwargs_stay_top_level():
    """Only sampling keys are routed into `options`; ollama's own top-level
    fields (format, keep_alive, think) must stay where the API expects them."""
    route = respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(200, json=OLLAMA_CHAT_RESPONSE)
    )

    provider = OllamaProvider({"base_url": "http://localhost:11434", "model": "llama3"})
    await provider.complete(MESSAGES, format="json", keep_alive="5m", temperature=0.4)

    body = json.loads(route.calls.last.request.content)
    assert body["format"] == "json"
    assert body["keep_alive"] == "5m"
    assert body["options"] == {"temperature": 0.4}


@respx.mock
async def test_ollama_omits_options_when_no_parameters():
    """No parameters → no `options` key at all, so the model keeps its own
    Modelfile defaults instead of being handed an empty object."""
    route = respx.post("http://localhost:11434/api/chat").mock(
        return_value=httpx.Response(200, json=OLLAMA_CHAT_RESPONSE)
    )

    provider = OllamaProvider({"base_url": "http://localhost:11434", "model": "llama3"})
    await provider.complete(MESSAGES)

    body = json.loads(route.calls.last.request.content)
    assert "options" not in body


def test_ollama_supports_tools():
    provider = OllamaProvider({"model": "llama3"})
    assert provider.supports_tools() is True


def test_ollama_supports_vision():
    assert OllamaProvider({"model": "llava"}).supports_vision() is True
    assert OllamaProvider({"model": "llava-13b"}).supports_vision() is True
    assert OllamaProvider({"model": "my-vision-model"}).supports_vision() is True
    assert OllamaProvider({"model": "llama3"}).supports_vision() is False


# ===================================================================
# OpenAI-Compatible
# ===================================================================


@respx.mock
async def test_openai_compat_complete():
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_CHAT_RESPONSE)
    )

    provider = OpenAICompatProvider(
        {"base_url": "https://api.openai.com/v1", "model": "gpt-4o", "api_key": "sk-test"}
    )
    result = await provider.complete(MESSAGES)

    assert isinstance(result, CompletionResponse)
    assert result.content == "Hello from OpenAI!"
    assert result.provider == "openai"
    assert result.usage["input_tokens"] == 15
    assert result.usage["output_tokens"] == 25
    assert result.cost > 0


def test_openai_compat_supports_tools():
    provider = OpenAICompatProvider({"model": "gpt-4o", "api_key": "sk-test"})
    assert provider.supports_tools() is True


@respx.mock
async def test_openai_compat_sends_configured_parameters():
    """`parameters` from the model block must reach the request body.

    The schema documents them as "passed verbatim to the provider"; before this
    they were accepted and silently dropped for this source.
    """
    route = respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_CHAT_RESPONSE)
    )

    provider = OpenAICompatProvider(
        {
            "model": "gpt-4o",
            "api_key": "sk-test",
            "parameters": {"temperature": 0.2, "max_tokens": 512},
        }
    )
    await provider.complete(MESSAGES)

    body = json.loads(route.calls.last.request.content)
    assert body["temperature"] == 0.2
    assert body["max_tokens"] == 512


@respx.mock
async def test_openai_compat_call_kwargs_override_configured_parameters():
    """Per-call kwargs win over configured parameters — same precedence as
    LiteLLMProvider's `{**self.parameters, **kwargs}`."""
    route = respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_CHAT_RESPONSE)
    )

    provider = OpenAICompatProvider(
        {"model": "gpt-4o", "api_key": "sk-test", "parameters": {"temperature": 0.2}}
    )
    await provider.complete(MESSAGES, temperature=0.9)

    body = json.loads(route.calls.last.request.content)
    assert body["temperature"] == 0.9


@respx.mock
async def test_openai_compat_stream_sends_configured_parameters():
    route = respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, text="data: [DONE]\n\n")
    )

    provider = OpenAICompatProvider(
        {"model": "gpt-4o", "api_key": "sk-test", "parameters": {"temperature": 0.3}}
    )
    async for _ in provider.stream(MESSAGES):
        pass

    body = json.loads(route.calls.last.request.content)
    assert body["temperature"] == 0.3


async def test_openai_compat_missing_api_key_fails_fast(monkeypatch):
    """No API key → fail fast with a clear ModelProviderError instead of an
    empty 'Authorization: Bearer ' header that httpx rejects as illegal."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    provider = OpenAICompatProvider(
        {
            "base_url": "https://api.anthropic.com/v1",
            "model": "claude-sonnet-4-6",
            "api_key_env": "ANTHROPIC_API_KEY",
        }
    )

    with pytest.raises(ModelProviderError) as exc_info:
        await provider.complete(MESSAGES)

    assert exc_info.value.code == "model_missing_api_key"
    assert "ANTHROPIC_API_KEY" in exc_info.value.hint


OPENAI_TOOL_CALL_RESPONSE = {
    "id": "chatcmpl-tc",
    "object": "chat.completion",
    "choices": [
        {
            "index": 0,
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "calc_roi",
                            "arguments": '{"monthly_volume": 100, "minutes_saved": 5}',
                        },
                    }
                ],
            },
            "finish_reason": "tool_calls",
        }
    ],
    "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
}


@respx.mock
async def test_openai_compat_normalizes_tool_calls():
    """The API returns tool_calls in OpenAI nested shape
    ({function: {name, arguments-as-json-string}}). complete() must normalize
    to the flat canonical shape {id, name, arguments-as-dict} that astromesh's
    orchestration patterns expect — otherwise patterns.py does tc["name"] and
    raises KeyError: 'name'."""
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_TOOL_CALL_RESPONSE)
    )

    provider = OpenAICompatProvider(
        {"base_url": "https://api.openai.com/v1", "model": "gpt-4o", "api_key": "sk-test"}
    )
    result = await provider.complete(MESSAGES)

    assert result.tool_calls == [
        {
            "id": "call_1",
            "name": "calc_roi",
            "arguments": {"monthly_volume": 100, "minutes_saved": 5},
        }
    ]


REASONING_TOOL_CALL_RESPONSE = {
    "id": "chatcmpl-reason",
    "object": "chat.completion",
    "choices": [
        {
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "",
                "reasoning_content": "The user wants ROI; I'll call calc_roi.",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "calc_roi", "arguments": '{"inversion": 1000}'},
                    }
                ],
            },
            "finish_reason": "tool_calls",
        }
    ],
    "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
}


@respx.mock
async def test_openai_compat_captures_reasoning_content():
    """Thinking models (Kimi k2.5/k2.6 on Moonshot) return a reasoning_content
    field that MUST be surfaced on CompletionResponse — the ReAct pattern echoes
    it back on the next turn's assistant message, or the API 400s. A normal
    response without the field yields None."""
    respx.post("https://api.moonshot.ai/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=REASONING_TOOL_CALL_RESPONSE)
    )
    provider = OpenAICompatProvider(
        {"base_url": "https://api.moonshot.ai/v1", "model": "kimi-k2.5", "api_key": "sk-test"}
    )
    result = await provider.complete(MESSAGES)
    assert result.reasoning_content == "The user wants ROI; I'll call calc_roi."


@respx.mock
async def test_openai_compat_reasoning_content_none_when_absent():
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_CHAT_RESPONSE)
    )
    provider = OpenAICompatProvider(
        {"base_url": "https://api.openai.com/v1", "model": "gpt-4o", "api_key": "sk-test"}
    )
    result = await provider.complete(MESSAGES)
    assert result.reasoning_content is None


def test_normalize_tool_calls_arg_shapes():
    """_normalize_tool_calls handles non-string-args paths: an already-dict
    arguments value passes through unchanged, a malformed JSON string is
    preserved as {"_raw": ...} for debuggability, and None input yields []."""
    # (a) arguments already a dict — passes through unchanged
    already_dict = _normalize_tool_calls(
        [{"id": "c1", "function": {"name": "f", "arguments": {"k": "v"}}}]
    )
    assert already_dict == [{"id": "c1", "name": "f", "arguments": {"k": "v"}}]

    # (b) malformed JSON string — preserved under "_raw"
    malformed = _normalize_tool_calls(
        [{"id": "c2", "function": {"name": "g", "arguments": "{not json"}}]
    )
    assert malformed == [{"id": "c2", "name": "g", "arguments": {"_raw": "{not json"}}]

    # (c) None input — empty list
    assert _normalize_tool_calls(None) == []


# ===================================================================
# vLLM
# ===================================================================


@respx.mock
async def test_vllm_complete():
    respx.post("http://localhost:8000/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_CHAT_RESPONSE)
    )

    provider = VLLMProvider({"base_url": "http://localhost:8000", "model": "my-model"})
    result = await provider.complete(MESSAGES)

    assert isinstance(result, CompletionResponse)
    assert result.content == "Hello from OpenAI!"
    assert result.provider == "vllm"
    assert result.usage["input_tokens"] == 15


# ===================================================================
# llama.cpp
# ===================================================================


@respx.mock
async def test_llamacpp_complete():
    respx.post("http://localhost:8080/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_CHAT_RESPONSE)
    )

    provider = LlamaCppProvider({"base_url": "http://localhost:8080", "model": "local-llama"})
    result = await provider.complete(MESSAGES)

    assert isinstance(result, CompletionResponse)
    assert result.content == "Hello from OpenAI!"
    assert result.provider == "llamacpp"
    assert result.cost == 0.0


# ===================================================================
# HuggingFace TGI
# ===================================================================


@respx.mock
async def test_hf_tgi_complete():
    respx.post("http://localhost:8080/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_CHAT_RESPONSE)
    )

    provider = HFTGIProvider({"base_url": "http://localhost:8080", "model": "tgi-model"})
    result = await provider.complete(MESSAGES)

    assert isinstance(result, CompletionResponse)
    assert result.content == "Hello from OpenAI!"
    assert result.provider == "hf_tgi"
    assert result.cost == 0.0


# ===================================================================
# ONNX
# ===================================================================


def test_onnx_provider_init():
    provider = ONNXProvider({"model_path": "/tmp/model.onnx", "model": "my-onnx"})
    assert provider.model_path == "/tmp/model.onnx"
    assert provider.model_name == "my-onnx"
    assert provider.supports_tools() is False
    assert provider.supports_vision() is False
    assert provider.estimated_cost("any", 100, 100) == 0.0
    assert provider._session is None


# ===================================================================
# _provider_label + Kimi pricing (Task 1)
# ===================================================================


def test_provider_label_maps_by_model_prefix():
    assert _provider_label("kimi-k2.5") == "kimi"
    assert _provider_label("kimi-k2.6") == "kimi"
    assert _provider_label("moonshot-v1-8k") == "kimi"
    assert _provider_label("claude-3-5-sonnet") == "anthropic"
    assert _provider_label("gpt-4o") == "openai"
    assert _provider_label("o3-mini") == "openai"
    assert _provider_label("mistral-large") == "openai_compat"


def test_estimated_cost_kimi_nonzero():
    provider = OpenAICompatProvider({"model": "kimi-k2.5", "api_key": "sk-test"})
    # 1000 in + 1000 out → 0.0006 + 0.0025
    assert provider.estimated_cost("kimi-k2.5", 1000, 1000) == pytest.approx(0.0031)
    assert provider.estimated_cost("kimi-k2.6", 1000, 1000) == pytest.approx(0.00495)


@respx.mock
async def test_openai_compat_kimi_reports_kimi_provider_and_cost():
    respx.post("https://api.moonshot.ai/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=OPENAI_CHAT_RESPONSE)
    )
    provider = OpenAICompatProvider(
        {"base_url": "https://api.moonshot.ai/v1", "model": "kimi-k2.5", "api_key": "sk-test"}
    )
    result = await provider.complete(MESSAGES)
    assert result.provider == "kimi"
    assert result.cost > 0


@respx.mock
async def test_openai_compat_muse_reports_meta_provider_and_cost():
    respx.post("https://openrouter.ai/api/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "hola"}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 1000},
            },
        )
    )
    provider = OpenAICompatProvider(
        {
            "base_url": "https://openrouter.ai/api/v1",
            "model": "meta/muse-spark-open",
            "api_key": "sk-test",
        }
    )
    result = await provider.complete(MESSAGES)
    assert result.provider == "meta"
    assert provider.estimated_cost("meta/muse-spark-open", 1000, 1000) == pytest.approx(0.0055)
    assert result.cost == pytest.approx(0.0055)


@respx.mock
async def test_openai_compat_muse_tool_call_con_argumentos_invalidos_conserva_raw():
    respx.post("https://openrouter.ai/api/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "buscar_producto",
                                        "arguments": "{no json",
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )
    )
    provider = OpenAICompatProvider(
        {
            "base_url": "https://openrouter.ai/api/v1",
            "model": "meta/muse-spark-open",
            "api_key": "sk-test",
        }
    )
    result = await provider.complete(MESSAGES)
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0]["name"] == "buscar_producto"
    assert result.tool_calls[0]["arguments"] == {"_raw": "{no json"}


def test_provider_label_muse():
    assert _provider_label("meta/muse-spark-open") == "meta"
    assert _provider_label("muse-spark") == "meta"
    # negativo: otro modelo con prefijo "meta-" no es Muse
    assert _provider_label("meta-llama/Llama-3.1-8B") == "openai_compat"


def test_estimated_cost_muse_cached_input_rate():
    provider = OpenAICompatProvider({"model": "meta/muse-spark-open", "api_key": "sk-test"})
    # 1000 de entrada, todos cacheados, 0 salida: 1000 * 0.00015/1000
    assert provider.estimated_cost("meta/muse-spark-open", 1000, 0, 1000) == pytest.approx(0.00015)


# ===================================================================
# Cache pricing + cache_read_input_tokens (Task 1)
# ===================================================================


def test_estimated_cost_applies_cache_discount():
    provider = OpenAICompatProvider({"model": "kimi-k2.5", "api_key": "sk-test"})
    # 2000 input, 1000 cacheados, 500 output:
    #   uncached 1000 * 0.0006/1000 = 0.0006
    #   cached   1000 * 0.0001/1000 = 0.0001
    #   output    500 * 0.0025/1000 = 0.00125
    assert provider.estimated_cost("kimi-k2.5", 2000, 500, 1000) == pytest.approx(0.00195)
    # sin cache = comportamiento previo
    assert provider.estimated_cost("kimi-k2.5", 2000, 500, 0) == pytest.approx(
        (2000 / 1000) * 0.0006 + (500 / 1000) * 0.0025
    )


def test_estimated_cost_clamps_cached_to_input():
    provider = OpenAICompatProvider({"model": "kimi-k2.5", "api_key": "sk-test"})
    # cached > input → se clampa a input; todo cacheado
    assert provider.estimated_cost("kimi-k2.5", 1000, 0, 5000) == pytest.approx(
        (1000 / 1000) * 0.0001
    )


def test_estimated_cost_no_cache_rate_no_discount():
    provider = OpenAICompatProvider({"model": "gpt-4o", "api_key": "sk-test"})
    # gpt-4o no está en CACHE_INPUT_PRICING → la porción "cacheada" se cobra a tarifa normal
    assert provider.estimated_cost("gpt-4o", 1000, 0, 500) == pytest.approx((1000 / 1000) * 0.0025)


@respx.mock
async def test_complete_exposes_cache_read_input_tokens():
    body = {
        "choices": [{"message": {"content": "ok"}}],
        "usage": {"prompt_tokens": 2000, "completion_tokens": 500, "cached_tokens": 1000},
    }
    respx.post("https://api.moonshot.ai/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=body)
    )
    provider = OpenAICompatProvider(
        {"base_url": "https://api.moonshot.ai/v1", "model": "kimi-k2.5", "api_key": "sk-test"}
    )
    result = await provider.complete(MESSAGES)
    assert result.usage["cache_read_input_tokens"] == 1000
    assert result.usage["input_tokens"] == 2000
    assert result.cost == pytest.approx(0.00195)


def test_estimated_cost_cache_discount_k26():
    provider = OpenAICompatProvider({"model": "kimi-k2.6", "api_key": "sk-test"})
    # 2000 input, 1000 cached, 500 output:
    #   uncached 1000 * 0.00095/1000 + cached 1000 * 0.00016/1000 + output 500 * 0.0040/1000
    assert provider.estimated_cost("kimi-k2.6", 2000, 500, 1000) == pytest.approx(
        (1000 / 1000) * 0.00095 + (1000 / 1000) * 0.00016 + (500 / 1000) * 0.0040
    )


# La tabla PUBLICADA por Moonshot, en USD por 1M de tokens, leída el 2026-09-08 de
# platform.kimi.ai/docs/pricing/chat-{k26,k27-code,k3}. Se declara en las unidades
# del vendedor a propósito: el error probable no es copiar mal un número, es
# perder un cero al dividir por 1000, y eso cobra 10x sin que nada falle. Escrita
# en per-1k a los dos lados, el test compararía el mismo desliz contra sí mismo.
#
# `kimi-k2.5` no está: Moonshot lo dio de baja (404 desde el 2026-09-08) y ya no
# publica su precio, así que no hay tabla contra la cual fijarlo.
TARIFA_PUBLICADA_POR_1M = {
    # modelo: (entrada cache-miss, entrada cache-hit, salida)
    "kimi-k2.6": (0.95, 0.16, 4.00),
    "kimi-k2.7-code": (0.95, 0.19, 4.00),
    "kimi-k2.7-code-highspeed": (1.90, 0.38, 8.00),
    "kimi-k3": (3.00, 0.30, 15.00),
}


@pytest.mark.parametrize("modelo", sorted(TARIFA_PUBLICADA_POR_1M))
def test_pricing_kimi_coincide_con_la_tabla_publicada(modelo):
    por_1m_in, por_1m_hit, por_1m_out = TARIFA_PUBLICADA_POR_1M[modelo]
    assert PRICING[modelo] == pytest.approx((por_1m_in / 1000, por_1m_out / 1000))
    assert CACHE_INPUT_PRICING[modelo] == pytest.approx(por_1m_hit / 1000)


def test_todo_kimi_con_precio_tiene_tarifa_cacheada():
    """Un kimi en PRICING y no en CACHE_INPUT_PRICING sobrefactura y no falla.

    `estimated_cost` cae a la tarifa de cache-miss cuando no encuentra la
    cacheada, así que el descuento del contexto cacheado —que en k3 es 10x—
    desaparece en silencio.
    """
    con_precio = {m for m in PRICING if m.startswith("kimi")}
    assert con_precio - set(CACHE_INPUT_PRICING) == set()


# ===================================================================
# Lectura de tokens cacheados: cada proveedor los pone en otro lado
# ===================================================================


def test_reads_cached_tokens_from_the_openai_nested_shape():
    """OpenAI los anida en prompt_tokens_details; leerlos de la raíz da 0 siempre.

    El costo se sobreestima en silencio: estimated_cost() descuenta los cacheados,
    así que un system prompt grande se factura entero en cada vuelta cuando en
    realidad el proveedor lo cobró con descuento.
    """
    from astromesh.providers.base import read_cached_tokens

    assert (
        read_cached_tokens(
            {"prompt_tokens": 4015, "prompt_tokens_details": {"cached_tokens": 4015}}
        )
        == 4015
    )


def test_reads_cached_tokens_from_the_moonshot_root_shape():
    """Moonshot los duplica en la raíz — por eso el bug no se notaba acá."""
    from astromesh.providers.base import read_cached_tokens

    assert read_cached_tokens({"prompt_tokens": 4015, "cached_tokens": 4015}) == 4015


def test_reads_cached_tokens_from_the_anthropic_shape():
    """La clave que LiteLLM normaliza para Anthropic."""
    from astromesh.providers.base import read_cached_tokens

    assert read_cached_tokens({"cache_read_input_tokens": 900}) == 900


def test_cached_tokens_defaults_to_zero_when_absent():
    from astromesh.providers.base import read_cached_tokens

    assert read_cached_tokens({"prompt_tokens": 100}) == 0
    assert read_cached_tokens({}) == 0


def test_the_nested_shape_wins_over_a_null_root_value():
    """Un proveedor puede mandar la raíz en null y el valor real anidado."""
    from astromesh.providers.base import read_cached_tokens

    usage = {"cached_tokens": None, "prompt_tokens_details": {"cached_tokens": 512}}
    assert read_cached_tokens(usage) == 512


def test_a_malformed_details_block_does_not_explode():
    from astromesh.providers.base import read_cached_tokens

    assert read_cached_tokens({"prompt_tokens_details": None}) == 0
    assert read_cached_tokens({"prompt_tokens_details": "raro"}) == 0


@respx.mock
async def test_complete_reads_cache_from_the_openai_nested_shape():
    """El caso real de OpenAI/Azure, que antes se leía como 0."""
    body = {
        "choices": [{"message": {"content": "ok"}}],
        "usage": {
            "prompt_tokens": 2000,
            "completion_tokens": 500,
            "prompt_tokens_details": {"cached_tokens": 1000},
        },
    }
    respx.post("https://api.moonshot.ai/v1/chat/completions").mock(
        return_value=httpx.Response(200, json=body)
    )
    provider = OpenAICompatProvider(
        {"base_url": "https://api.moonshot.ai/v1", "model": "kimi-k2.5", "api_key": "sk-test"}
    )
    result = await provider.complete(MESSAGES)
    assert result.usage["cache_read_input_tokens"] == 1000
    assert result.cost == pytest.approx(0.00195)


# ---------------------------------------------------------------------------
# El error del proveedor tiene que llegar entero
# ---------------------------------------------------------------------------

# El cuerpo REAL que devuelve Moonshot cuando un tool tiene un nombre inválido.
# Se copia literal a propósito: es la clase de mensaje que el adapter tiraba a
# la basura, y el único que dice qué hay que arreglar.
MOONSHOT_400 = {
    "error": {
        "message": (
            "Invalid request: function name is invalid, must start with a "
            "letter and can contain letters, numbers, underscores, and dashes"
        ),
        "type": "invalid_request_error",
    }
}


@respx.mock
async def test_openai_compat_complete_conserva_el_cuerpo_del_error():
    """Un 4xx del proveedor llega con lo que el proveedor dijo.

    Antes era `resp.raise_for_status()` pelado, que descarta el cuerpo: quien
    operaba recibía "Client error '400 Bad Request' for url ..." y tenía que
    adivinar, contra el proveedor vivo, cuál de las N cosas del payload estaba
    mal. Medido en dev: seis hipótesis falsificadas a mano antes de dar con la
    buena, teniendo el proveedor la respuesta exacta desde el primer intento.
    """
    respx.post("https://api.moonshot.ai/v1/chat/completions").mock(
        return_value=httpx.Response(400, json=MOONSHOT_400)
    )
    provider = OpenAICompatProvider(
        {"base_url": "https://api.moonshot.ai/v1", "model": "kimi-k2.5", "api_key": "sk-test"}
    )

    with pytest.raises(ModelProviderError) as exc:
        await provider.complete(MESSAGES)

    assert "function name is invalid" in str(exc.value)
    assert "400" in str(exc.value)


@respx.mock
async def test_openai_compat_complete_no_filtra_la_api_key():
    """El mensaje viaja hasta la pantalla del cliente: la credencial no va."""
    respx.post("https://api.moonshot.ai/v1/chat/completions").mock(
        return_value=httpx.Response(401, text="unauthorized")
    )
    provider = OpenAICompatProvider(
        {
            "base_url": "https://api.moonshot.ai/v1",
            "model": "kimi-k2.5",
            "api_key": "sk-super-secreta",
        }
    )

    with pytest.raises(ModelProviderError) as exc:
        await provider.complete(MESSAGES)

    assert "sk-super-secreta" not in str(exc.value)
    assert "sk-super-secreta" not in (exc.value.hint or "")


@respx.mock
async def test_openai_compat_stream_conserva_el_cuerpo_del_error():
    """El camino de streaming tenía el MISMO `raise_for_status` pelado."""
    respx.post("https://api.moonshot.ai/v1/chat/completions").mock(
        return_value=httpx.Response(400, json=MOONSHOT_400)
    )
    provider = OpenAICompatProvider(
        {"base_url": "https://api.moonshot.ai/v1", "model": "kimi-k2.5", "api_key": "sk-test"}
    )

    with pytest.raises(ModelProviderError) as exc:
        async for _ in provider.stream(MESSAGES):
            pass

    assert "function name is invalid" in str(exc.value)


@respx.mock
async def test_openai_compat_cuerpo_enorme_se_recorta():
    """Un ingress que devuelve un HTML gigante no puede llenar el log."""
    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(500, text="x" * 20_000)
    )
    provider = OpenAICompatProvider(
        {"base_url": "https://api.openai.com/v1", "model": "gpt-4o", "api_key": "sk-test"}
    )

    with pytest.raises(ModelProviderError) as exc:
        await provider.complete(MESSAGES)

    assert len(str(exc.value)) < 2_000
