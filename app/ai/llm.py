"""What the assistant needs from any language model. Knows nothing about a specific provider."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ToolCall:
    """A request from the model to run a tool. The arguments are unchecked JSON text."""

    id: str
    name: str
    arguments: str
    # Opaque data some providers attach and require back unchanged with the result.
    provider_data: Any = None


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: Sequence[ToolCall] = ()
    # Only for role "tool": which call this is the result of.
    tool_call_id: str | None = None


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class LLMReply:
    """Either tool calls to run, or text for the employee."""

    text: str = ""
    tool_calls: Sequence[ToolCall] = field(default_factory=tuple)
    input_tokens: int = 0
    output_tokens: int = 0


class LLMError(Exception):
    """The provider did not give a usable reply. The message holds no request content."""


class LLMClient(Protocol):
    model: str

    def complete(
        self, messages: Sequence[Message], tools: Sequence[ToolDefinition], timeout: float
    ) -> LLMReply:
        """Send the whole conversation and return the next reply, or raise LLMError.

        `timeout` limits all attempts together, in seconds.
        """
        ...
