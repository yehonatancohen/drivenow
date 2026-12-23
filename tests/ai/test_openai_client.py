"""The provider client against a small local server that speaks the same protocol."""

import json
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import pytest

from app.ai.llm import LLMError, Message, ToolCall, ToolDefinition
from app.ai.openai_client import OpenAICompatibleClient

TOOL = ToolDefinition("get_available_cars", "Free cars", {"type": "object", "properties": {}})


class Provider:
    """Answers with the queued (status, message) pairs and remembers the requests."""

    def __init__(self) -> None:
        self.replies: list[tuple[int, dict[str, Any]]] = []
        self.requests: list[dict[str, Any]] = []
        self.delay = 0.0
        self.url = ""


@pytest.fixture
def provider() -> Iterator[Provider]:
    state = Provider()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            state.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            time.sleep(state.delay)
            status, message = state.replies.pop(0) if state.replies else (500, {})
            body = {
                "id": "1",
                "object": "chat.completion",
                "created": 0,
                "model": "test",
                "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 15},
            }
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_port}/v1"
    Thread(target=server.serve_forever, daemon=True).start()
    yield state
    server.shutdown()


@pytest.fixture
def make_client(provider: Provider) -> Callable[..., OpenAICompatibleClient]:
    def make(**changes: Any) -> OpenAICompatibleClient:
        options: dict[str, Any] = {
            "api_key": "secret-key",
            "base_url": provider.url,
            "model": "test",
            "timeout": 5,
            "max_retries": 1,
            "max_output_tokens": 500,
            "reasoning_effort": "none",
        }
        return OpenAICompatibleClient(**{**options, **changes})

    return make


def test_tool_call_round_trip(
    provider: Provider, make_client: Callable[..., OpenAICompatibleClient]
) -> None:
    call = {
        "id": "abc",
        "type": "function",
        "function": {"name": "get_available_cars", "arguments": "{}"},
        "extra_content": {"google": {"thought_signature": "signed"}},
    }
    provider.replies = [
        (200, {"role": "assistant", "content": None, "tool_calls": [call]}),
        (200, {"role": "assistant", "content": "3 cars"}),
    ]
    client = make_client()
    question = Message("user", "How many?")

    first = client.complete([question], [TOOL], timeout=5)
    signature = call["extra_content"]
    assert first.tool_calls == [ToolCall("abc", "get_available_cars", "{}", signature)]
    assert (first.input_tokens, first.output_tokens) == (7, 8)

    history = [
        question,
        Message("assistant", "", tool_calls=first.tool_calls),
        Message("tool", '{"total": 3}', tool_call_id="abc"),
    ]
    assert client.complete(history, [TOOL], timeout=5).text == "3 cars"

    sent = provider.requests[1]
    assert sent["messages"][1]["tool_calls"] == [call]
    assert sent["messages"][2] == {"role": "tool", "content": '{"total": 3}', "tool_call_id": "abc"}
    assert sent["tools"][0]["function"]["name"] == "get_available_cars"
    assert (sent["reasoning_effort"], sent["max_completion_tokens"]) == ("none", 500)


def test_one_retry_after_a_temporary_failure(
    provider: Provider, make_client: Callable[..., OpenAICompatibleClient]
) -> None:
    provider.replies = [(429, {}), (200, {"role": "assistant", "content": "ok"})]
    assert make_client().complete([Message("user", "?")], [TOOL], timeout=5).text == "ok"


def test_repeated_failure_becomes_one_error_type(
    provider: Provider, make_client: Callable[..., OpenAICompatibleClient]
) -> None:
    provider.replies = [(500, {}), (500, {})]
    with pytest.raises(LLMError, match="InternalServerError"):
        make_client().complete([Message("user", "?")], [TOOL], timeout=5)
    assert len(provider.requests) == 2


def test_a_slow_provider_is_cut_off(
    provider: Provider, make_client: Callable[..., OpenAICompatibleClient]
) -> None:
    provider.delay = 1
    with pytest.raises(LLMError, match="APITimeoutError"):
        make_client(max_retries=0).complete([Message("user", "?")], [TOOL], timeout=0.2)


def test_reasoning_effort_is_left_out_when_not_set(
    provider: Provider, make_client: Callable[..., OpenAICompatibleClient]
) -> None:
    provider.replies = [(200, {"role": "assistant", "content": "ok"})]
    make_client(reasoning_effort=None).complete([Message("user", "?")], [TOOL], timeout=5)
    assert "reasoning_effort" not in provider.requests[0]
