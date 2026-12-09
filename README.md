# OpsAgentRunner

OpsAgentRunner is a Python/FastAPI proof of concept for a mobile-voice Operations Copilot for Managers on Duty (MoDs). It investigates a mobile voice degradation question by collecting evidence from several monitoring sources, correlates the evidence and produces a citable, structured incident assessment.

The project addresses the following exercise scenario:

> MoDs currently open disconnected tools to diagnose mobile voice degradation. The Copilot should call multiple monitoring tools and return one citable answer. NETSCOUT nGeniusONE and Downdetector are the starting sources.

This repository provides a mock monitoring platform, a provider-independent agent runner, a local Ollama model client and automated tests. All monitored systems run behind one FastAPI API in this exercise. That consolidation keeps the implementation self-contained while preserving a realistic data-flow boundary: in production, the mock endpoints can be replaced with adapters for real services without changing the runner.

## What the system does

Given a prompt such as “Investigate the mobile voice degradation in Lisbon,” the system:

1. Calls all six read-only tools in parallel:
   - NETSCOUT voice performance
   - Downdetector customer reports
   - OSS/NMS network alarms
   - Change management
   - Topology/CMDB
   - Weather conditions
2. Applies a six-call tool budget and configurable run, model and tool deadlines.
3. Uses the model to correlate the returned evidence and produce a structured `IncidentAssessment`.
4. Emits structured trace events for executed calls and runner outcomes.
5. Marks unavailable sources explicitly instead of inventing evidence.

The result distinguishes:

- measured service quality,
- customer-reported impact,
- infrastructure alarms and dependencies,
- recent changes,
- environmental factors,
- observed facts versus hypotheses,
- missing or conflicting evidence.

## Architecture

```text
MoD CLI / future chat UI
          |
          v
+--------------------------+
| Agent orchestration      |
| - OpsAgentRunner         |
| - 6-call call budget     |
| - configurable deadlines |
| - retry and cancellation |
| - trace events           |
+------------+-------------+
             |
             v
+--------------------------+
| ModelClient interface    |
| OllamaModelClient        |
+------------+-------------+
             |
             v
+--------------------------+
| Tool registry/adapters   |
+------+-----+-----+-------+
       |     |     |       |
       v     v     v       v
+-----------------------------------------+
| Mock monitoring API (FastAPI)           |
| NETSCOUT | Downdetector | OSS/NMS       |
| Changes  | Topology     | Weather       |
+-----------------------------------------+
```

### Request flow

1. The CLI or a future API client creates an `OpsAgentRunner` run.
2. The runner creates a run ID and starts the overall deadline.
3. The runner sends the prompt and registered tool descriptions to a `ModelClient`.
4. The runner collects the six required evidence sources concurrently with `asyncio.gather`.
5. Tool results are attached to the model conversation as tool messages.
6. The model receives only the collected evidence and is asked for the final `IncidentAssessment`.
7. Final text and the structured trace are returned to the caller.

In the mock deployment, all external systems are exposed through one FastAPI process and contacted concurrently. This is an exercise simplification with no loss of generality: production adapters can call separate NETSCOUT, OSS, CMDB, change, crowd-source and weather services, while keeping the same registry and runner contracts.

### Data sources

| Source | Tool | Why it is useful |
|---|---|---|
| NETSCOUT nGeniusONE | `get_voice_performance` | Objective voice KPIs such as setup success, drop rate, MOS, jitter and packet loss. |
| Downdetector | `get_customer_reports` | Independent customer-impact and report-volume signals. |
| OSS/NMS | `get_network_alarms` | Active critical alarms, affected elements and infrastructure faults. |
| Change management | `get_recent_changes` | Correlates deployments and configuration changes with incident timing. |
| Topology/CMDB | `get_network_topology` | Identifies the IMS path, dependencies and element health. |
| Weather | `get_weather_conditions` | Helps assess severe-weather conditions that could affect access or transport. |

Additional real-world sources that can be added behind the same ToolRegistry include:

- RAN performance management for cell- and sector-level congestion.
- CDR/CDR-quality data for call failures and signaling error codes.
- IMS/SIP trace analytics for registration and session-establishment failures.
- XDR/packet capture telemetry for deep transport and media-quality diagnosis.
- Incident/ticket history for known issues and confirmed incident timelines.
- Identity/device telemetry, where authorised, for handset-versus-network triage.

These additions should remain read-only and should not expose raw subscriber identifiers in model prompts or trace events.

## Infrastructure and scalability

For the exercise:

- **Runtime:** Python 3.13 and FastAPI.
- **Agent orchestration:** `asyncio`, with concurrent tool fan-out.
- **Model:** Ollama-compatible local model for interactive use.
- **Source boundary:** mocked HTTP endpoints in one FastAPI application.
- **Tests:** pytest and pytest-asyncio.

For production, the intended evolution is:

```text
UI/API gateway
  -> authenticated copilot service
  -> orchestrator and model gateway
  -> source adapter pool
  -> source-specific APIs, event streams or caches
```

Scale it by separating the copilot API and source adapters into independent services only when deployment requirements justify it. Horizontal scaling of stateless agent replicas can be paired with autoscaling, timeouts, circuit breakers, cache warming and per-source rate limits. Evidence should be stored with source, region, observation time, freshness and confidence metadata.

Future scale-out options include:

- asynchronous source polling and event ingestion,
- Redis or another cache for short-lived KPI snapshots,
- a regional evidence cache to reduce repeated upstream requests,
- queue-backed investigation jobs for large or long-running analysis,
- model routing to smaller, faster models for extraction and larger models for final synthesis,
- distributed tracing and metrics such as tool latency, retry rate, unavailable-source rate and deadline hits,
- source credentials held in a secrets manager rather than environment variables or source arguments.

## Runner behavior

### Model interface

`ModelClient` is a protocol rather than a concrete Ollama dependency:

- `ToolUseResponse` contains one or more `ToolCall` objects.
- `FinalResponse` contains the final answer text.
- Ollama is the current implementation; the interface permits deterministic test doubles and alternate providers.

The runner feeds the model the registered tool definitions, conversation messages, tool results and required evidence. It also forces structured JSON from the Ollama client for final assessments.

### Parallel calls

A model turn can request several tools. The runner starts accepted tool calls concurrently and preserves call-result order in the conversation. In the current exercise, the six required sources are collected concurrently, even though the system is a single FastAPI process.

### Tool-call budget

The runner defaults to at most six tool calls per run. The budget is counted per actual call, not per model turn.

If a model turn requests eight tools and only six calls remain:

- the first six calls execute,
- the remaining two receive `skipped_budget` trace events,
- no more calls execute for the rest of the run.

Side-effecting calls are additionally deduplicated by tool name and canonical arguments. Duplicate calls still emit a `deduplicated` event, but the underlying side-effecting handler executes once.

### Timeouts and cancellation

All runner deadlines are configurable through `OpsAgentRunner` parameters. This is important for local Ollama deployments, where model generation can legitimately take much longer than cloud-model inference.

The CLI intentionally uses extended interactive values: 300 seconds for the complete run, 240 seconds for model calls and 10 seconds per tool attempt. It also allows one retry for transient timeout or transient-tool errors. Permanent exceptions are raised once and are not retried.

`CancelledError` propagates so callers can stop a run cleanly and the runner emits a cancellation trace event. A slow tool cannot exceed the remaining overall deadline. For faster hosted models or automated environments, the timeout values can be reduced as appropriate.

### Retry policy

- timeout: retry once, then report `timeout`,
- `TransientToolError`: retry once, then report `failed`,
- source unavailable: report `unavailable` and do not retry,
- permanent or unknown exception: report `failed` and do not retry,
- cancellation: stop immediately and propagate.

### Trace and privacy

Every event contains:

- timestamp,
- run ID,
- step number,
- tool name,
- status,
- attempt number,
- latency in milliseconds.

Events contain operational metadata only. They must not contain credentials, secrets, prompts, raw subscriber data or source payloads. The optional `event_sink` callback can send events to logging or an observability backend; the default sink is Python logging.

## Citable and evidence-safe answers

The Ollama final-response schema requires the following fields:

- `incident_status`
- `summary`
- `customer_impact`
- `source_findings`
- `correlations`
- `contributing_factors`
- `recommendations`
- `missing_evidence`
- `start_time`

The source findings identify which source was available or unavailable. The report separates:

- direct source observations,
- correlations,
- hypotheses,
- confidence,
- recommendations,
- missing evidence.

The system does not claim a confirmed root cause unless evidence supports it.

## Running locally

### 1. Requirements

- Linux, macOS or WSL
- Python 3.13
- [uv](https://docs.astral.sh/uv/)
- Ollama for the real local-model CLI

### 2. Install dependencies

```bash
uv sync
```

### 3. Start Ollama

On a host or VM that exposes Ollama:

```bash
OLLAMA_HOST=0.0.0.0:11434 ollama serve
```

Pull and choose a model, for example:

```bash
ollama pull llama3.1:8b
ollama pull gemma4:latest
```

The client automatically reads `OLLAMA_HOST`. It otherwise detects the WSL default gateway or falls back to `http://localhost:11434`.

### 4. Start the mock API

From the repository root:

```bash
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Health check:

```bash
curl http://127.0.0.1:8000/health
```

API documentation is available at:

- `http://127.0.0.1:8000/redoc`

### 5. Run the Copilot CLI

Activate or use `uv` directly:

```bash
uv run python -m app.agent.cli --model gemma4:latest --scenario conflicting-evidence
```

Available scenarios:

- `normal`
- `voice-degradation`
- `conflicting-evidence`

You can also supply a prompt:

```bash
uv run python -m app.agent.cli \
  "Investigate repeated call drops in Lisbon." \
  --model gemma4:latest \
  --scenario voice-degradation
```

The CLI sets the scenario in the shared simulator, invokes the tool registry and prints the final JSON assessment and runner trace events.

## Simulator controls

Set a scenario through the API:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/simulator/scenarios/normal
curl -X POST http://127.0.0.1:8000/api/v1/simulator/scenarios/voice-degradation
curl -X POST http://127.0.0.1:8000/api/v1/simulator/scenarios/conflicting-evidence
```

Inspect a source:

```bash
curl http://127.0.0.1:8000/api/v1/netscout/voice-performance
curl http://127.0.0.1:8000/api/v1/downdetector/customer-reports
curl http://127.0.0.1:8000/api/v1/oss/alarms
```

Simulate an outage:

```bash
curl -X PUT http://127.0.0.1:8000/api/v1/simulator/outages/netscout \
  -H "Content-Type: application/json" \
  -d '{"enabled": true}'
```

Available outage sources are `netscout`, `downdetector`, `oss`, `changes`, `topology` and `weather`.

## API endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | API health |
| `GET` | `/api/v1/netscout/voice-performance` | Voice KPI snapshot |
| `GET` | `/api/v1/downdetector/customer-reports` | Customer report snapshot |
| `GET` | `/api/v1/oss/alarms` | OSS/NMS alarms |
| `GET` | `/api/v1/changes/recent` | Recent changes |
| `GET` | `/api/v1/topology` | Network topology and dependencies |
| `GET` | `/api/v1/weather` | Regional weather |
| `POST` | `/api/v1/simulator/scenarios/{scenario}` | Activate a scenario |
| `PUT` | `/api/v1/simulator/outages/{source}` | Enable or disable a source outage |

## Tests

Run the complete suite:

```bash
uv run pytest -v
```

The suite covers:

- budget exhaustion when one model turn requests more than the remaining budget,
- timeout once followed by successful retry,
- permanent error with exactly one attempt,
- duplicate side-effecting calls executing once,
- separate model and tool timeout behavior,
- overall deadline enforcement,
- cancellation propagation,
- Ollama final/tool-response handling and model configuration,
- all six registered tools,
- representative source data,
- unavailable sources,
- invalid regions.

The focused runner tests are in `tests/test_agent_runner.py`; source and model tests are in `tests/test_ollama_client.py` and `tests/test_tool_registry.py`.

## Requirements coverage

| Exercise requirement | Implementation |
|---|---|
| Infrastructure architecture and scaling | Architecture, data flow, production scaling, caching, queues and observability described above |
| NETSCOUT and Downdetector sources | Mock adapters and REST endpoints |
| Additional telecom sources | OSS/NMS, change management, topology/CMDB and weather |
| `ModelClient` protocol | `ToolUseResponse` or `FinalResponse` per model turn |
| Multiple tool requests per turn | Accepted and gathered concurrently |
| Six-call budget counted per call | Remaining calls accepted; extra calls emit `skipped_budget` |
| Configurable overall deadline | The CLI uses 300 seconds for local Ollama generations |
| Configurable per-tool timeout | The CLI uses 10 seconds per tool attempt |
| Clean cancellation | `CancelledError` propagation and cancellation trace |
| Structured JSON trace | Run ID, step, tool, status, attempt, latency, timestamp |
| Trace privacy | No secrets or raw payloads in emitted trace events |
| Timeout retry | Transient timeout retried once |
| Permanent-error policy | Permanent errors attempted once |
| Side-effect deduplication | Canonical tool-plus-argument deduplication |
| Automated tests | pytest suite with deterministic mock model and tools |

## Repository map

- `app/main.py` - FastAPI application
- `app/routers/sources.py` - mock monitoring and simulator endpoints
- `app/data.py` - scenario and outage state
- `app/agent/runner.py` - orchestration, budgets, deadlines, retries, tracing
- `app/agent/model_client.py` - provider-independent model response types and protocol
- `app/agent/ollama_client.py` - Ollama implementation
- `app/agent/registry.py` - tool registration and execution
- `app/agent/register_tools.py` - six Copilot tools
- `app/agent/report.py` - structured incident assessment schema
- `app/agent/cli.py` - interactive scenario runner
- `tests/` - runner, model and registry tests
