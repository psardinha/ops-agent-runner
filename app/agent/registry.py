from dataclasses import dataclass
from typing import Any, Awaitable, Callable


ToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class Tool:
  name: str
  description: str
  handler: ToolHandler
  parameters: dict[str, Any]
  # side_effecting = False means the tool is read-only
  side_effecting: bool = False


class ToolRegistry:
  def __init__(self):
    self._tools: dict[str, Tool] = {}

  def register(self, tool: Tool) -> None:
    if tool.name in self._tools:
      raise ValueError(f"Tool already registered: {tool.name}")
    self._tools[tool.name] = tool

  def get(self, name: str) -> Tool:
    if name not in self._tools:
      raise KeyError(f"Unknown tool: {name}")
    return self._tools[name]

  def definitions(self) -> list[dict[str, Any]]:
    """Return descriptions for the model."""
    return [{"name": tool.name, "description": tool.description, "parameters": tool.parameters} for tool in self._tools.values()]

  async def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute a registered tool."""
    tool = self.get(name)
    return await tool.handler(arguments)
