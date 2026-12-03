"""Provider layer: key-only authentication, OpenAI streaming, per-collection overrides."""

import json
from types import SimpleNamespace

import httpx

from ancora.config import Settings
from ancora.services.chat import resolve_model
from ancora.services.llm import AnthropicGenerator, ChatTurn, OpenAIGenerator, providers_status
from ancora.services.retrieval import RetrievedChunk

CHUNK = RetrievedChunk(
    chunk_id="c1",
    document_id="d1",
    filename="catalog.pdf",
    content="Garrafa Térmica 750 ml - R$ 89,90",
    page_start=2,
    page_end=2,
    score=1.0,
    rrf=0.03,
    semantic_rank=1,
    keyword_rank=1,
)


def sse_body(*chunks: dict) -> bytes:
    return b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n"


def completion_chunk(content=None, finish=None, usage=None):
    return {
        "id": "x",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "gpt-6.2-sol",
        "choices": []
        if usage
        else [{"index": 0, "delta": {"content": content} if content else {}, "finish_reason": finish}],
        **({"usage": usage} if usage else {}),
    }


async def collect(gen, **kwargs):
    defaults = {"question": "tem garrafa?", "chunks": [CHUNK], "history": [], "instructions": "Be brief."}
    return [e async for e in gen.stream(**{**defaults, **kwargs})]


async def test_openai_streams_answer_with_key_only():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        body = sse_body(
            completion_chunk("Temos sim! "),
            completion_chunk("Custa R$ 89,90.", finish="stop"),
            completion_chunk(usage={"prompt_tokens": 120, "completion_tokens": 9, "total_tokens": 129}),
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    settings = Settings(**{"OPENAI_API_KEY": "sk-test"}, openai_reasoning_effort="low")
    gen = OpenAIGenerator(settings, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    events = await collect(gen, history=[ChatTurn("user", "oi"), ChatTurn("assistant", "Olá!")])

    assert "".join(e.text for e in events if e.type == "delta") == "Temos sim! Custa R$ 89,90."
    done = events[-1]
    assert done.type == "done" and done.data["output_tokens"] == 9 and done.data["provider"] == "openai"
    assert seen["auth"] == "Bearer sk-test"
    body = seen["body"]
    assert body["model"] == "gpt-6.2-sol"
    assert body["reasoning_effort"] == "low"
    assert "temperature" not in body and "max_completion_tokens" in body
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "user"]
    assert "Be brief." in body["messages"][0]["content"]
    assert "Garrafa Térmica" in body["messages"][-1]["content"]


async def test_openai_auth_error_is_reported_cleanly():
    def handler(request):
        return httpx.Response(401, json={"error": {"message": "bad key", "type": "invalid_request_error"}})

    settings = Settings(**{"OPENAI_API_KEY": "sk-wrong"})
    gen = OpenAIGenerator(settings, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    events = await collect(gen)
    assert events[-1].type == "error" and events[-1].data["code"] == "llm_auth"


async def test_missing_keys_never_fall_back_to_other_credentials(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = Settings(**{"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": ""})
    for gen in (AnthropicGenerator(settings), OpenAIGenerator(settings)):
        assert not gen.configured()
        events = await collect(gen)
        assert events == [events[0]] and events[0].data["code"] == "llm_not_configured"


def test_providers_status_does_not_leak_keys():
    status = providers_status()
    assert set(status) == {"anthropic", "openai", "extractive"}
    assert status["extractive"]["configured"] is True
    assert "sk-" not in json.dumps(status)


def test_collection_can_override_provider_and_model():
    assert resolve_model(SimpleNamespace(settings={})) == ("extractive", None)  # test env default
    assert resolve_model(
        SimpleNamespace(settings={"llm_provider": "openai", "llm_model": "gpt-6.2-astra"})
    ) == (
        "openai",
        "gpt-6.2-astra",
    )
    assert resolve_model(SimpleNamespace(settings={"llm_provider": "bogus"}))[0] == "extractive"
