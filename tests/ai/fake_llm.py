"""A stand-in for the model. It says exactly what the test tells it to say."""

import json
from collections.abc import Callable, Sequence
from typing import Any

from app.ai.llm import LLMReply, Message, ToolCall, ToolDefinition

Step = LLMReply | Exception | Callable[[Sequence[Message]], LLMReply]


def use_tool(name: str, **arguments: Any) -> LLMReply:
    return LLMReply(
        tool_calls=[ToolCall("call-1", name, json.dumps(arguments))],
        input_tokens=100,
        output_tokens=10,
    )


def say(text: str) -> LLMReply:
    return LLMReply(text=text, input_tokens=100, output_tokens=10)


class FakeLLM:
    model = "fake"

    def __init__(self, *script: Step) -> None:
        self._script = list(script)
        self.requests: list[list[Message]] = []
        self.offered_tools: list[str] = []

    def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition], timeout: float
    ) -> LLMReply:
        self.requests.append(list(messages))
        self.offered_tools = [tool.name for tool in tools]
        # The last step repeats, for a model that never stops.
        step = self._script.pop(0) if len(self._script) > 1 else self._script[0]
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, LLMReply) else step(messages)

    @property
    def last_tool_result(self) -> dict[str, Any]:
        """What the backend told the model after its last tool call."""
        message = self.requests[-1][-1]
        assert message.role == "tool"
        result: dict[str, Any] = json.loads(message.content)
        return result
