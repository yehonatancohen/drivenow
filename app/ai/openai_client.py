"""Connects the assistant to any provider with an OpenAI-compatible Chat Completions API."""

from collections.abc import Sequence
from typing import Any

import openai

from app.ai.llm import LLMError, LLMReply, Message, ToolCall, ToolDefinition


class OpenAICompatibleClient:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout: float,
        max_retries: int,
        max_output_tokens: int,
        reasoning_effort: str | None,
    ) -> None:
        self.model = model
        self._timeout = timeout
        self._attempts = max_retries + 1
        self._options: dict[str, Any] = {"max_completion_tokens": max_output_tokens}
        if reasoning_effort:
            self._options["reasoning_effort"] = reasoning_effort
        # The library retries timeouts, rate limits and server errors, with a growing pause.
        self._client = openai.OpenAI(api_key=api_key, base_url=base_url, max_retries=max_retries)

    def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition], timeout: float
    ) -> LLMReply:
        request: dict[str, Any] = {
            "model": self.model,
            "messages": [_to_api(message) for message in messages],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in tools
            ],
            "timeout": min(self._timeout, timeout / self._attempts),
            **self._options,
        }
        try:
            response = self._client.chat.completions.create(**request)
        except openai.OpenAIError as error:
            # Only the type: the text can repeat parts of the request.
            raise LLMError(type(error).__name__) from None
        if not response.choices:
            raise LLMError("EmptyResponse")
        message = response.choices[0].message
        return LLMReply(
            text=message.content or "",
            tool_calls=[
                ToolCall(call.id, call.function.name, call.function.arguments)
                for call in message.tool_calls or []
                if call.type == "function"
            ],
            input_tokens=response.usage.prompt_tokens if response.usage else 0,
            output_tokens=response.usage.completion_tokens if response.usage else 0,
        )


def _to_api(message: Message) -> dict[str, Any]:
    result: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        result["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id is not None:
        result["tool_call_id"] = message.tool_call_id
    return result
