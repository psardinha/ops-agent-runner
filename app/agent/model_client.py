from dataclasses import dataclass
from typing import Any, Protocol, Sequence


@dataclass
class ToolCall:
  name: str
  arguments: dict[str, Any]


@dataclass
class ToolUseResponse:
  tool_calls: list[ToolCall]
  assistant_text: str = ""


@dataclass
class FinalResponse:
  text: str


ModelResponse = ToolUseResponse | FinalResponse


class ModelClient(Protocol):
  async def generate(self,
                     messages: Sequence[dict[str, Any]],
                     tools: list[dict[str, Any]]) -> ModelResponse:
    """Generate a final answer or request one or more tools."""
    ...
