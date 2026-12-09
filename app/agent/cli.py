import argparse
import asyncio
import logging
import sys

from app.data import simulator, SCENARIOS
from app.agent.ollama_client import OllamaModelClient
from app.agent.register_tools import create_tool_registry
from app.agent.runner import OpsAgentRunner



SYSTEM_PROMPT = """\
You are a mobile network operations engineer investigating voice-service incidents.

INVESTIGATION

Use all six read-only sources:
1. NETSCOUT voice performance
2. Downdetector customer reports
3. OSS network alarms
4. Recent changes
5. Network topology
6. Weather conditions

Attempt every source. If a source is unavailable, continue with the others.

TOOL EXECUTION

- Request each of the six sources exactly once.
- Request all six sources in a single tool-call response when possible.
- Do not substitute assumed or remembered findings for tool results.
- Treat a tool result containing an error as an attempted but unavailable source.
- Do not claim that a source was queried unless its tool was actually executed.
- Do not produce progress updates or partial findings.
- Do not produce a final report until all six sources have been attempted.
- If a source fails, continue with the remaining sources.

REPORT

Return a single JSON object conforming to the IncidentAssessment schema.

Populate all required fields:
- incident_status: Overall incident assessment.
- summary: Incident summary.
- customer_impact: Impact on customers.
- source_findings: Findings from each of the six sources.
- correlations: Evidence correlation and conflicting signals.
- contributing_factors: Distinct hypotheses with confidence and reasoning.
- recommendations: Recommended next diagnostic steps.
- missing_evidence: Missing, incomplete or unavailable evidence.
- start_time: Established incident start time, or null if unknown.

Include one source_findings entry for each source, identifying its name, availability status and relevant findings.

REASONING RULES

Evidence integrity:
- Treat tool responses as the source of truth.
- Never invent data, findings or timestamps.
- Distinguish measured metrics, customer reports, infrastructure status and hypotheses.
- Identify unavailable, incomplete or stale evidence.

Evidence assessment:
- Assess customer reports separately from measured network performance.
- Increased customer reports with normal network metrics do not confirm network degradation.
- Normal element availability does not guarantee service health.
- Consider alarms, topology dependencies, performance baselines and recent changes.
- Consider source reliability, freshness and coverage.

Correlation and conclusions:
- Correlate alarms, performance, topology, customer reports and recent changes.
- Identify supporting and conflicting evidence.
- Correlation does not prove causation.
- A recent change is a possible contributing factor, not proof of causation.
- Do not claim an unverified root cause.
- Explicitly state when evidence is insufficient or contradictory.

Confidence:
- Assign confidence to individual contributing factors.
- Use only high, medium or low.
- Justify confidence using the strength and consistency of evidence.
- Each contributing factor must represent a distinct hypothesis.
- Do not invent contributing factors when evidence does not support them.

Incident timing:
- Do not infer incident start time from event timestamps.
- Use null when the start time is unknown.

Recommendations:
- Recommend diagnostic actions relevant to the evidence.
- Prioritise actions that distinguish between competing hypotheses.
- Identify additional evidence needed to confirm or reject hypotheses.
- Never execute network changes or remediation.

COMPLETENESS

- Complete every report field.
- Include all six source findings, even when a source is unavailable.
- Use empty lists when no findings, factors or recommendations are justified.
- Do not add fields outside the IncidentAssessment schema.
- Return only valid JSON matching the schema.
"""


def parse_args():
  parser = argparse.ArgumentParser(description="Mobile Voice Operations Copilot")
  parser.add_argument("prompt",
                      nargs="?",
                      default="Investigate the mobile voice degradation in Lisbon.",
                      help="Incident investigation request")
  parser.add_argument("--model", default="llama3.1:8b", help="Ollama model to use")
  parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="voice-degradation", help="Simulator scenario")

  return parser.parse_args()


async def main():
  args = parse_args()
  logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

  simulator.set_scenario(args.scenario)

  print("\n================================")
  print(" MOBILE VOICE OPERATIONS COPILOT")
  print("================================")
  print(f"Model: {args.model}")
  print(f"Scenario: {args.scenario}")
  print(f"Request: {args.prompt}")
  print("================================\n")

  model = OllamaModelClient(model=args.model)
  print(f"Connecting to Ollama at: {model.host}")
  registry = create_tool_registry()
  print(f"Registered tools: {len(registry.definitions())}")

  for tool in registry.definitions():
    print(f"  - {tool['name']}")

  runner = OpsAgentRunner(model=model,
                          registry=registry,
                          system_prompt=SYSTEM_PROMPT,
                          max_tool_calls=6,
                          overall_timeout=300.0,
                          model_timeout=240.0,
                          per_tool_timeout=10.0,
                          # With next line uncommented, the model decide which tools to call
                          #required_tool_names=(),
                          max_retries=1)

  print("\nStarting investigation...\n")

  try:
    result = await runner.run(args.prompt)

    print("\n========================================")
    print(" INVESTIGATION RESULT")
    print("========================================\n")

    print(result.text)

    print("\n========================================")
    print(" INVESTIGATION COMPLETED")
    print("========================================")

  except asyncio.CancelledError:
    print("\nInvestigation cancelled.")
    raise

  except Exception as exc:
    print(f"\nInvestigation failed: {exc}")
    logging.exception("Agent execution error")
    sys.exit(1)


if __name__ == "__main__":
  try:
    asyncio.run(main())
  except KeyboardInterrupt:
    print("\nStopped by user.")
