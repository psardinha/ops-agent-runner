import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from app.agent.model_client import FinalResponse, ModelClient, ToolUseResponse
from app.agent.registry import ToolRegistry


logger = logging.getLogger(__name__)


class TransientToolError(Exception):
  """An error that may succeed on retry."""


INCIDENT_TOOLS = ("get_voice_performance",
                  "get_customer_reports",
                  "get_network_alarms",
                  "get_recent_changes",
                  "get_network_topology",
                  "get_weather_conditions")


DEFAULT_SYSTEM_PROMPT = ("You are a mobile voice network operations copilot. "
                         "Investigate using available evidence. Distinguish retrieved "
                         "evidence from hypotheses. Clearly report unavailable sources. "
                         "Never perform network changes or remediation.")


class OpsAgentRunner:
  def __init__(self,
               model: ModelClient,
               registry: ToolRegistry,
               *,
               system_prompt: str = DEFAULT_SYSTEM_PROMPT,
               max_tool_calls: int = 6,
               overall_timeout: float = 30.0,
               model_timeout: float = 20.0,
               per_tool_timeout: float = 10.0,
               max_retries: int = 1,
               max_model_turns: int = 12,
               required_tool_names: tuple[str, ...] | None = None,
               required_tool_arguments: dict[str, Any] | None = None,
               event_sink: Callable[[dict[str, Any]], None] | None = None):
    if max_tool_calls < 1:
      raise ValueError("max_tool_calls must be at least 1")
    if overall_timeout <= 0:
      raise ValueError("overall_timeout must be positive")
    if model_timeout <= 0 or per_tool_timeout <= 0:
      raise ValueError("Timeouts must be positive")
    if max_retries < 0:
      raise ValueError("max_retries cannot be negative")

    registered_names = {definition["name"] for definition in registry.definitions()}

    # Automatically collect all six sources when the complete incident toolset is registered.
    if required_tool_names is None:
      if all(name in registered_names for name in INCIDENT_TOOLS):
        required_tool_names = INCIDENT_TOOLS

    if required_tool_names:
      if len(required_tool_names) > max_tool_calls:
        raise ValueError("Required tools cannot exceed max_tool_calls")

      for name in required_tool_names:
        # Just checking the tools...
        registry.get(name)

    self.model = model
    self.registry = registry
    self.system_prompt = system_prompt
    self.max_tool_calls = max_tool_calls
    self.overall_timeout = overall_timeout
    self.model_timeout = model_timeout
    self.per_tool_timeout = per_tool_timeout
    self.max_retries = max_retries
    self.max_model_turns = max_model_turns
    self.required_tool_names = required_tool_names
    self.required_tool_arguments = required_tool_arguments or {}
    self.event_sink = event_sink


  def _emit(self,
            run_id: str,
            step: int,
            tool: str,
            status: str,
            attempt: int,
            latency_ms: float) -> None:
    event = {"timestamp": datetime.now(timezone.utc).isoformat(),
             "run_id": run_id,
             "step": step,
             "tool": tool,
             "status": status,
             "attempt": attempt,
             "latency_ms": round(latency_ms, 2)}
    try:
      if self.event_sink:
        self.event_sink(event)
      else:
        logger.info(json.dumps(event))
    except Exception:
        logger.warning("Could not write agent trace event")


  async def _execute_with_retries(self,
                                  run_id: str,
                                  step: int,
                                  tool_name: str,
                                  arguments: dict[str, Any]) -> dict[str, Any]:
    for attempt in range(1, self.max_retries + 2):
      started = time.monotonic()
      try:
        async with asyncio.timeout(self.per_tool_timeout):
          result = await self.registry.execute(tool_name, arguments)
        self._emit(run_id, step, tool_name, "success", attempt, (time.monotonic() - started) * 1000)
        return result

      except asyncio.CancelledError:
        self._emit(run_id, step, tool_name, "cancelled", attempt, (time.monotonic() - started) * 1000)
        raise

      except TimeoutError:
        status = "retrying" if attempt <= self.max_retries else "timeout"
        self._emit(run_id, step, tool_name, status, attempt, (time.monotonic() - started) * 1000)
        if attempt > self.max_retries:
          return {"status": "unavailable", "error": "Tool execution timed out."}

      except TransientToolError:
        status = "retrying" if attempt <= self.max_retries  else "failed"
        self._emit(run_id, step, tool_name, status, attempt, (time.monotonic() - started) * 1000)
        if attempt > self.max_retries:
          return {"status": "failed", "error": "Tool execution failed."}

      except Exception as exc:
        unavailable = type(exc).__name__ == "SourceUnavailableError"
        self._emit(run_id, step, tool_name, "unavailable" if unavailable else "failed", attempt, (time.monotonic() - started) * 1000)
        return {"status": "unavailable" if unavailable else "failed",
                "error": "Source is unavailable." if unavailable else "Tool execution failed."}

    return {"status": "failed", "error": "Tool execution failed."}


  async def _execute_tool(self,
                          run_id: str,
                          step: int,
                          tool_name: str,
                          arguments: dict[str, Any],
                          in_flight: dict[str, asyncio.Task]) -> dict[str, Any]:
    try:
      tool = self.registry.get(tool_name)
    except KeyError:
      self._emit(run_id, step, tool_name, "failed", 1,  0)
      return {"status": "failed", "error": "Unknown tool."}

    if not tool.side_effecting:
      return await self._execute_with_retries(run_id, step, tool_name, arguments)

    canonical_arguments = json.dumps(arguments, sort_keys=True, separators=(",", ":"), default=str)
    key = f"{tool_name}:{canonical_arguments}"
    existing_task = in_flight.get(key)

    if existing_task is not None:
      started = time.monotonic()
      result = await existing_task
      self._emit(run_id, step, tool_name, "deduplicated", 1, (time.monotonic() - started) * 1000)
      return result

    task = asyncio.create_task(self._execute_with_retries(run_id, step, tool_name, arguments))
    in_flight[key] = task
    return await task


  async def _collect_required_sources(self,
                                      run_id: str,
                                      in_flight: dict[str, asyncio.Task]) -> list[dict[str, Any]]:
    tasks = [self._execute_tool(run_id, step, tool_name, dict(self.required_tool_arguments), in_flight)
             for step, tool_name in enumerate(self.required_tool_names or (), start=1)]
    return await asyncio.gather(*tasks)


  async def _run_model_tool_calls(self,
                                  run_id: str,
                                  messages: list[dict[str, Any]],
                                  in_flight: dict[str, asyncio.Task]) -> FinalResponse:
    """In model-driven mode, the model decide which tools to call"""
    
    calls_used = 0
    step = 0

    for _ in range(self.max_model_turns):
      available_tools = self.registry.definitions() if calls_used < self.max_tool_calls else []
      try:
        async with asyncio.timeout(self.model_timeout):
          response = await self.model.generate(messages, available_tools)

      except TimeoutError:
        self._emit(run_id, step + 1, "__model__", "timeout", 1, 0)
        return FinalResponse("The model did not respond within its configured time limit. The investigation may be incomplete.")

      if isinstance(response, FinalResponse):
        return response
      if not isinstance(response, ToolUseResponse):
        return FinalResponse("The model returned an unsupported response.")

      remaining = self.max_tool_calls - calls_used
      accepted = response.tool_calls[:remaining]
      skipped = response.tool_calls[remaining:]

      messages.append({"role": "assistant",
                       "content": response.assistant_text,
                       "tool_calls": [{"name": call.name, "arguments": call.arguments} for call in response.tool_calls]})

      tasks = []
      for call in accepted:
        calls_used += 1
        step += 1
        tasks.append(self._execute_tool(run_id, step, call.name, call.arguments, in_flight))

      results = await asyncio.gather(*tasks)

      for call, result in zip(accepted, results):
        messages.append({"role": "tool",
                         "tool_name": call.name,
                         "content": json.dumps(result, default=str)})
      for call in skipped:
        step += 1
        self._emit(run_id, step, call.name, "skipped_budget", 0, 0)

        messages.append({"role": "tool",
                         "tool_name": call.name,
                         "content": json.dumps({"status": "skipped",
                                                "error": "Maximum tool-call budget reached."})})

    return FinalResponse("The investigation reached its maximum number of model turns.")
  

  async def run(self, user_message: str) -> FinalResponse:
    run_id = str(uuid.uuid4())
    started = time.monotonic()
    deadline = started + self.overall_timeout

    messages = [{"role": "system", "content": self.system_prompt},
                {"role": "user", "content": user_message}]
    in_flight: dict[str, asyncio.Task] = {}

    try:
      async with asyncio.timeout_at(deadline):
        if self.required_tool_names:
          evidence = await self._collect_required_sources(run_id, in_flight)
          messages.append({"role": "assistant",
                           "content": "",
                           "tool_calls": [{"name": name, "arguments": self.required_tool_arguments}
                                          for name in self.required_tool_names]})

          for name, result in zip(self.required_tool_names, evidence):
            messages.append({"role": "tool",
                             "tool_name": name,
                             "content": json.dumps(result,  default=str)})
          messages.append({"role": "user",
                           "content": ("All required sources have been attempted. "
                                       "Use the tool results above as the only source of evidence. Produce the final incident "
                                       "assessment now. Do not request more tools.")})
          remaining = deadline - time.monotonic()
          try:
            async with asyncio.timeout(min(self.model_timeout, remaining)):
              response = await self.model.generate(messages, [])
          except TimeoutError:
            return FinalResponse("The model did not respond within its configured time limit. The investigation may be incomplete.")

          if isinstance(response, FinalResponse):
            return response
          return FinalResponse("The model attempted additional tool calls after the required sources had been collected.")

        return await self._run_model_tool_calls(run_id, messages, in_flight)

    except asyncio.CancelledError:
      self._emit(run_id, 0,  "__run__", "cancelled", 1, (time.monotonic() - started) * 1000)
      raise

    except TimeoutError:
      self._emit(run_id, 0, "__run__", "deadline_exceeded", 1, (time.monotonic() - started) * 1000)
      return FinalResponse("The operation exceeded its overall time limit. The investigation may be incomplete.")
