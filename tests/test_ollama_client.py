import os
import pytest

from app.agent.model_client import FinalResponse, ToolUseResponse
from app.agent.ollama_client import OllamaModelClient
from app.agent.register_tools import create_tool_registry
from types import SimpleNamespace


@pytest.mark.asyncio
async def test_ollama_returns_final_response():
  """Integration test: Ollama responds to a normal question."""

  client = OllamaModelClient()
  result = await client.generate(messages=[{"role": "user",
                                            "content": "In one sentence, explain what call drop rate means."}],
                                 tools=[])
  assert isinstance(result, FinalResponse)
  assert result.text.strip()


@pytest.mark.asyncio
async def test_ollama_model_configuration():
  """Verify that the configured model is not empty."""

  client = OllamaModelClient()
  assert client.model


@pytest.mark.asyncio
async def test_ollama_can_request_a_tool(monkeypatch):
  """Verify that your OllamaModelClient correctly handles a tool call returned by Ollama."""

  client = OllamaModelClient()
  registry = create_tool_registry()
  mock_tool_call = SimpleNamespace(function=SimpleNamespace(name="get_voice_performance", arguments={"region": "Lisbon"}))
  # Simulate Ollama returning a tool call in the assistant message
  mock_response = SimpleNamespace(message=SimpleNamespace(tool_calls=[mock_tool_call], content=""))

  async def mock_chat(**kwargs):
    expected_tools = {"get_voice_performance", "get_customer_reports", "get_network_alarms",
                      "get_recent_changes", "get_network_topology", "get_weather_conditions"}
    actual_tools = {tool["function"]["name"] for tool in kwargs["tools"]}
    assert actual_tools == expected_tools
    assert "format" not in kwargs
    return mock_response

  # Replace the client's chat method with our mock version
  monkeypatch.setattr(client.client, "chat", mock_chat)
  result = await client.generate(messages=[{"role": "user",
                                            "content": "Check live voice performance in Lisbon."}],
                                 tools=registry.definitions())
  assert isinstance(result, ToolUseResponse)
  assert len(result.tool_calls) == 1
  assert result.tool_calls[0].name == "get_voice_performance"
  assert result.tool_calls[0].arguments == {"region": "Lisbon"}
