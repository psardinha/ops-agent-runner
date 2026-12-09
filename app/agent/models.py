from dataclasses import dataclass
from typing import Any


@dataclass
class ToolCall:
  id: str
  name: str
  arguments: dict[str, Any]


@dataclass
class ToolUseResponse:
  tool_calls: list[ToolCall]


@dataclass
class FinalResponse:
  text: str


ModelResponse = ToolUseResponse | FinalResponse


@dataclass
class ToolResult:
  tool_call_id: str
  tool_name: str
  status: str
  result: dict[str, Any] | None = None
  error: str | None = None
