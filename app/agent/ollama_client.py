import os
import subprocess
from typing import Any, Sequence
from pydantic import ValidationError
from app.agent.report import IncidentAssessment


from ollama import AsyncClient

from app.agent.model_client import FinalResponse, ModelResponse, ToolCall, ToolUseResponse


def get_ollama_host() -> str:
  """Determine the host for Ollama API requests."""

  # Explicit configuration takes priority
  configured_host = os.getenv("OLLAMA_HOST")
  if configured_host:
    return configured_host

  # Automatically detect Windows host IP from WSL
  try:
    gateway = subprocess.check_output(["ip", "route", "show", "default"], text=True).split()[2]
    return f"http://{gateway}:11434"
  except (subprocess.CalledProcessError, IndexError, FileNotFoundError):
    return "http://localhost:11434"
    

class OllamaModelClient:
  """Ollama implementation of the provider-independent ModelClient."""

  def __init__(self, model: str | None = None, host: str | None = None):
    self.host = host or get_ollama_host()
    self.model = model or os.getenv("OLLAMA_MODEL", "qwen2.5:14b")
    self.client = AsyncClient(host=self.host)

  async def generate(self, messages: Sequence[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelResponse:
    chat_options = {"model": self.model,
                    "messages": self._convert_messages(messages),
                    "tools": self._convert_tools(tools),
                    "stream": False,
                    "think": False,
                    "options": {"temperature": 0, "num_predict": 1500},
                    "keep_alive": "5m"}

    # Apply the report schema only when requesting a final answer.
    if not tools:
      chat_options["format"] = IncidentAssessment.model_json_schema()

    response = await self.client.chat(**chat_options)

    assistant_message = response.message
    #print("OLLAMA TOOL CALLS:", assistant_message.tool_calls, flush=True)
    #print("OLLAMA CONTENT:", assistant_message.content, flush=True)
    tool_calls = assistant_message.tool_calls or []

    if tool_calls:
      # List of tools with arguments to be called by the agent.
      return ToolUseResponse(tool_calls=[ToolCall(name=call.function.name, arguments=dict(call.function.arguments))
                                         for call in tool_calls],
                             assistant_text=assistant_message.content or "")

    content = assistant_message.content or ""
    try:
      assessment = IncidentAssessment.model_validate_json(content)
    except ValidationError as exc:
      raise ValueError(f"Ollama returned an invalid incident assessment: {exc}") from exc

    return FinalResponse(text=assessment.model_dump_json(indent=2))
    # Old one to remove
    return FinalResponse(text=assistant_message.content or "")


  @staticmethod
  def _convert_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"type": "function",
             "function": {"name": tool["name"],
                          "description": tool["description"],
                          "parameters": tool["parameters"]}}
            for tool in tools]


  @staticmethod
  def _convert_messages(messages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    converted = []
    for message in messages:
      role = message["role"]

      if role == "assistant" and message.get("tool_calls"):
        # Tools to invoke are included in the assistant message
        converted.append({"role": "assistant",
                          "content": message.get("content", ""),
                          "tool_calls": [{"type": "function", "function": {"name": call["name"], "arguments": call["arguments"]}}
                                         for call in message["tool_calls"]]})
      elif role == "tool":
        # Tool's response is included as a tool message
        converted.append({"role": "tool", "tool_name": message["tool_name"], "content": message["content"]})
      else:
        # No tool call involved
        converted.append({"role": role, "content": message.get("content", "")})

    return converted
