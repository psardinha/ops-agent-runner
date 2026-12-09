import asyncio

import pytest

from app.agent.model_client import FinalResponse, ToolCall, ToolUseResponse
from app.agent.registry import Tool, ToolRegistry
from app.agent.runner import OpsAgentRunner, TransientToolError


class FakeModel:
  """Returns predetermined responses for deterministic tests."""

  def __init__(self, responses):
    self.responses = list(responses)
    self.calls = 0

  async def generate(self, messages, tools):
    self.calls += 1
    if not self.responses:
      raise AssertionError("FakeModel ran out of responses")
    return self.responses.pop(0)


def make_registry(name, handler, *, side_effecting=False):
  registry = ToolRegistry()
  registry.register(Tool(name=name,
                         description="Test tool",
                         handler=handler,
                         parameters={"type": "object", "properties": {}},
                         side_effecting=side_effecting))
  return registry


@pytest.mark.asyncio
async def test_budget_exhaustion_with_multiple_tool_requests():
  """Budget exhaustion: requests eight tools, verifies six execute and two are skipped."""

  executions = []
  async def handler(arguments):
     executions.append(arguments)
     return {"status": "ok"}

  registry = make_registry("test_tool", handler)
  model = FakeModel([ToolUseResponse(tool_calls=[ToolCall("test_tool", {"number": number}) for number in range(8)]),
                     FinalResponse("Investigation completed.")])

  events = []
  runner = OpsAgentRunner(model, registry, max_tool_calls=6, event_sink=events.append)
  result = await runner.run("Investigate the incident")
  assert result.text == "Investigation completed."
  assert len(executions) == 6

  skipped = [event for event in events if event["status"] == "skipped_budget"]
  assert len(skipped) == 2
  assert model.calls == 2


@pytest.mark.asyncio
async def test_tool_timeout_once_then_succeeds_on_retry():
  """Timeout then retry: verifies the tool times out once and succeeds on its second attempt."""

  attempts = 0

  async def handler(arguments):
    nonlocal attempts
    attempts += 1
    if attempts == 1:
      await asyncio.sleep(0.1)
    return {"status": "ok"}

  registry = make_registry("slow_tool", handler)
  model = FakeModel([ToolUseResponse([ToolCall("slow_tool", {})]), FinalResponse("Tool succeeded.")])

  events = []
  runner = OpsAgentRunner(model,
                          registry,
                          per_tool_timeout=0.01,
                          max_retries=1,
                          event_sink=events.append)

  result = await runner.run("Run the slow tool")
  assert result.text == "Tool succeeded."
  assert attempts == 2
  assert [event["status"] for event in events] == ["retrying", "success"]


@pytest.mark.asyncio
async def test_permanent_error_is_not_retried():
  """Permanent error: verifies a permanent failure is attempted only once."""

  attempts = 0

  async def handler(arguments):
    nonlocal attempts
    attempts += 1
    raise ValueError("Invalid tool arguments")

  registry = make_registry("broken_tool", handler)
  model = FakeModel([ToolUseResponse([ToolCall("broken_tool", {})]), FinalResponse("The tool failed.")])

  events = []
  runner = OpsAgentRunner(model,
                          registry,
                          max_retries=3,
                          event_sink=events.append)

  result = await runner.run("Run the broken tool")
  assert result.text == "The tool failed."
  assert attempts == 1
  assert [event["status"] for event in events] == ["failed"]


@pytest.mark.asyncio
async def test_identical_side_effecting_calls_execute_once():
  """Duplicate side-effecting calls: verifies identical calls execute the handler once."""

  executions = 0

  async def handler(arguments):
    nonlocal executions
    executions += 1
    return {"action": "completed"}

  registry = make_registry("perform_action", handler, side_effecting=True)
  model = FakeModel([ToolUseResponse([ToolCall("perform_action", {"target": "cell-123"}), ToolCall("perform_action", {"target": "cell-123"})]),
                    FinalResponse("Action completed.")])

  events = []
  runner = OpsAgentRunner(model, registry, event_sink=events.append)

  result = await runner.run("Perform the action")
  assert result.text == "Action completed."
  assert executions == 1
  assert [event["status"] for event in events] == ["success", "deduplicated"]



@pytest.mark.asyncio
async def test_model_timeout_is_separate_from_tool_timeout():
  """A slow model response uses the model timeout setting."""

  class SlowModel:
    async def generate(self, messages, tools):
      await asyncio.sleep(0.1)

  registry = ToolRegistry()
  events = []

  runner = OpsAgentRunner(SlowModel(),
                          registry,
                          overall_timeout=1.0,
                          model_timeout=0.01,
                          per_tool_timeout=10.0,
                          event_sink=events.append)

  result = await runner.run("Investigate voice quality")
  assert "model did not respond" in result.text.lower()
  assert any(event["status"] == "timeout" and event["tool"] == "__model__" for event in events)


@pytest.mark.asyncio
async def test_overall_deadline_stops_a_slow_tool():
  """The overall deadline applies even if the tool timeout is longer."""

  async def slow_handler(arguments):
    await asyncio.sleep(10)
    return {"status": "ok"}

  registry = make_registry("slow_tool", slow_handler)
  model = FakeModel([ToolUseResponse([ToolCall("slow_tool", {})])])

  events = []
  runner = OpsAgentRunner(model,
                          registry,
                          overall_timeout=0.05,
                          model_timeout=1.0,
                          per_tool_timeout=10.0,
                          event_sink=events.append)

  result = await runner.run("Run a slow investigation")
  assert "overall time limit" in result.text.lower()
  assert any(event["status"] == "deadline_exceeded" for event in events)


@pytest.mark.asyncio
async def test_cancellation_is_propagated():
  """Cancelling a run propagates cancellation to the model call."""

  class BlockingModel:
    def __init__(self):
      self.cancelled = False
      self.started = asyncio.Event()

    async def generate(self, messages, tools):
      self.started.set()

      try:
        await asyncio.Event().wait()
      except asyncio.CancelledError:
        self.cancelled = True
        raise


  model = BlockingModel()
  registry = ToolRegistry()
  events = []

  runner = OpsAgentRunner(model,
                          registry,
                          overall_timeout=10.0,
                          model_timeout=9.0,
                          event_sink=events.append)

  task = asyncio.create_task(runner.run("Investigate voice quality"))
  await model.started.wait()
  task.cancel()

  with pytest.raises(asyncio.CancelledError):
    await task
  assert model.cancelled is True
  assert any(event["status"] == "cancelled" and event["tool"] == "__run__" for event in events)



@pytest.mark.asyncio
async def test_identical_side_effecting_calls_execute_once():
  """Concurrent duplicate calls share one execution."""

  executions = 0

  async def handler(arguments):
    nonlocal executions
    executions += 1

    # Keep the first action in flight while the duplicate arrives.
    await asyncio.sleep(0.05)

    return {"action": "completed"}

  registry = make_registry("perform_action", handler, side_effecting=True)

  model = FakeModel([ToolUseResponse([ToolCall("perform_action", {"target": "cell-123"}), ToolCall("perform_action", {"target": "cell-123"})]),
                    FinalResponse("Action completed.")])

  events = []
  runner = OpsAgentRunner(model, registry, event_sink=events.append)

  result = await runner.run("Perform the action")
  assert result.text == "Action completed."
  assert executions == 1
  statuses = [event["status"] for event in events]
  assert statuses.count("success") == 1
  assert statuses.count("deduplicated") == 1
