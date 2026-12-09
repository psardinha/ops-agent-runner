# Design note: safe, evidence-led MoD assistance

## Shadow mode is a constraint

In the initial deployment, the Copilot runs in **shadow mode**. Its incident summaries, severity assessments, hypotheses, confidence levels and recommended next steps are advisory only. They are for MoD review; they do not open or close incidents, notify customers, change network configuration, or trigger remediation.

Before any output could trigger an action, the system would need an explicit, separately approved automation path. At minimum:

- validate source freshness, coverage and outage behavior against representative incidents;
- measure false-positive and false-negative rates and calibrate confidence and decision thresholds;
- define which actions are eligible, their scope and the evidence required for each;
- require human approval initially, with role-based authorization and an auditable approval record;
- enforce idempotency, blast-radius limits, rollback procedures and an emergency kill switch;
- monitor outcomes and retain a way to disable automation independently of the model.

The model itself must never have direct network write access. Any later automation should be a deterministic policy/workflow service that evaluates validated evidence and approved thresholds.

## Keep evidence separate from inference

Do not compress source observations and model conclusions into one narrative field. Preserve each source response as a separately attributable observation, then put correlations and hypotheses in a distinct inference section. Include source, region, observation time, status and a stable evidence ID so the MoD can trace a claim to the retrieved response. Prefer retaining the structured tool payload as evidence rather than asking the model to reproduce its values in prose.

An illustrative schema and conflicting-evidence response:

```json
{
  "incident_status": "conflicting_evidence",
  "region": "Lisbon",
  "evidence": [
    {
      "id": "E1",
      "source": "NETSCOUT nGeniusONE",
      "status": "available",
      "observed_at": "<timestamp returned by the source>",
      "observation": {
        "status": "normal",
        "call_setup_success_rate": 98.9,
        "call_drop_rate": 0.8,
        "average_mos": 4.1,
        "average_jitter_ms": 8,
        "packet_loss_percent": 0.2
      }
    },
    {
      "id": "E2",
      "source": "Downdetector",
      "status": "available",
      "observed_at": "<timestamp returned by the source>",
      "observation": {
        "status": "report_spike",
        "reports_last_hour": 185,
        "reports_previous_hour": 28,
        "report_increase_percent": 560.7,
        "main_categories": ["Mobile calls", "Voice quality", "Call connection"]
      }
    }
  ],
  "inference": {
    "assessment": "The sources disagree: NETSCOUT reports normal regional KPIs while Downdetector reports a sharp increase in customer reports.",
    "hypotheses": [
      {
        "statement": "A localized or intermittent issue may not be visible in the regional KPI aggregate.",
        "confidence": "medium",
        "supported_by": ["E2"],
        "limitations": ["E1"]
      }
    ],
    "root_cause_confirmed": false,
    "recommended_checks": [
      "Compare cell-level performance and historical baselines for the affected time window.",
      "Correlate report geography and timestamps with alarms and recent changes."
    ]
  },
  "actionability": {
    "mode": "shadow",
    "advisory_only": true,
    "action_taken": false
  }
}
```

These values match the repository's `conflicting-evidence` simulator scenario. The run experimented for this scenario is also a useful caution: despite source data of 185 reports versus 28 (a 560.7% increase) and NETSCOUT metrics of 98.9% setup success / MOS 4.1, the generated prose reported a 20% increase and normal-scenario KPI values. This illustrates why source observations should be preserved directly and why generated numbers should be checked against their evidence IDs.

The example preserves both signals; a report spike is evidence of increased reporting, not proof of network degradation and normal aggregate KPIs do not disprove a localized issue. The assessment should expose the disagreement and propose checks that can distinguish the hypotheses rather than silently selecting a “winner.” In production, numeric KPI thresholds and source interpretation should be defined against source semantics and operational baselines, not inferred from this illustrative payload.

## When a source is down

If a source is unavailable during an incident, say so plainly in its evidence entry, including the source name, unavailable status and a sanitized error category if known. Continue with the remaining sources and mark the overall assessment as `partial_evidence` or `insufficient_evidence`, as appropriate. Identify which conclusions are limited by the missing source and recommend a retry or an alternate evidence path.

In NETSCOUT's outage run experimented, NETSCOUT returned HTTP 503 and was traced as `unavailable`; the other five tools still returned results. Downdetector reported 12 reports versus 10 in the previous hour (20% increase). A suitable summary would be:

> NETSCOUT nGeniusONE was unavailable during this investigation, so current voice KPIs could not be verified. Downdetector reported 12 mobile-call reports, up 20% from the previous hour. The remaining sources showed no active OSS alarms or recent changes, operational topology and clear weather. These results do not establish whether voice quality is degraded; this is a partial-evidence assessment. Restore or retry NETSCOUT and check more granular RAN performance.

Do **not** fill in missing measurements, describe an unavailable source as normal, claim that all sources agree, or assert a confirmed root cause from the remaining evidence alone. Preserve the unavailable source as explicit evidence of a coverage gap, not as evidence for or against degradation.

## Fit with this exercise

The current `IncidentAssessment` includes source findings, correlations, contributing factors, recommendations and missing evidence. This note proposes a more explicit evidence/inference split and an actionability marker for a production-facing response. It is a design recommendation; it does not claim that the current Pydantic response model or CLI enforces shadow mode or this exact JSON schema.

The experiments executed across diverse scenarios demonstrate why factual verification is essential: a response can conform to the expected JSON schema while still misrepresenting or incorrectly reproducing values returned by the tools. Structural validity alone does not guarantee factual accuracy.



## Proposed production architecture

The sequence diagram below proposes how the proof of concept could evolve into a production service. A single-page application (SPA) communicates with a gateway (GW), which authenticates and throttles requests. On `POST /investigate`, the gateway creates a durable run record, places a job containing the `runID` on the input queue, and immediately returns `202 Accepted` with that ID.

The SPA then opens `GET /investigate/{runID}/events` using Server-Sent Events (SSE). The gateway verifies access and subscribes the connection to matching messages on the output queue. Backend tasks consume jobs from the input queue; each task runs one agent. The backend pool can be deployed on AWS ECS or Kubernetes and scaled independently from the gateway. Agents publish progress and completion events to the output queue, which the gateway routes to the corresponding authorized SSE connection. The final assessment and run status are persisted so a client can retrieve the outcome after reconnecting or if it misses the live stream.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant SPA
    participant GW as Gateway
    participant IQ as Input Queue
    participant Pool as ECS / Kubernetes Backend Pool
    participant Task as Backend Task
    participant Agent as OpsAgentRunner
    participant OQ as Output Queue
    participant DB as Run Store

    User->>SPA: Submit investigation
    SPA->>GW: POST /investigate
    GW->>GW: Authenticate and throttle
    GW->>DB: Create run (QUEUED)
    GW->>IQ: Publish job with runID
    GW-->>SPA: 202 Accepted + runID

    SPA->>GW: GET /investigate/{runID}/events
    GW->>DB: Verify access and run status
    GW->>OQ: Subscribe to events for runID
    GW-->>SPA: SSE connection established

    IQ->>Pool: Make queued job available
    Pool->>Task: Assign job to available task
    Task->>DB: Set status RUNNING
    Task->>Agent: Execute investigation

    loop Agent execution
        Agent->>Agent: Execute tool / analyse evidence
        Agent->>OQ: Publish progress event with runID
        OQ-->>GW: Deliver matching event
        GW-->>SPA: SSE progress event
    end

    Agent-->>Task: Final assessment
    Task->>DB: Persist result and COMPLETED status
    Task->>OQ: Publish completion event with runID
    OQ-->>GW: Deliver matching completion event
    GW-->>SPA: SSE completion event
    SPA-->>User: Display assessment
```

### Production considerations

- **Independent scaling:** Scale gateway instances for API and SSE connections, ECS/Kubernetes backend tasks for investigation throughput, and queues according to their separate workloads. Each backend task owns one agent, keeping concurrent runs isolated. Scale the task pool based on input-queue depth and job age, with limits for model and source capacity.
- **Queue routing:** Include the `runID` (and an authorized tenant/user reference where appropriate) in each job and output event. The output queue must support routing or fan-out to the gateway instance holding the matching SSE connection; a plain competing-consumer queue alone could deliver an event to the wrong gateway.
- **Reliability:** Make job handling idempotent by run ID, record terminal states such as `FAILED` and `CANCELLED`, and define retry and dead-letter behavior. Persist events or provide replay/last-event IDs so reconnecting clients can resume safely.
- **Access and privacy:** Authorize both run creation and run/event/result reads. Scope every event and stored result to its run and user/tenant. Keep credentials and raw personal data out of progress events.
- **Evidence and result handling:** Store the final structured assessment alongside source-attributed evidence, timestamps, and source availability. Keep advisory findings distinct from any future action workflow.
- **Shadow-mode boundary:** The proposed architecture streams progress and recommendations only. It does not grant the agent write access to network systems; any future action path would require the separate approvals and safeguards described above.

This is a target architecture, not a description of the current implementation. The current exercise runs the API, tool adapters, and agent locally; it does not yet include a browser SPA, gateway, durable input/output queues, ECS/Kubernetes backend task pool, or persistent run store. These components are proposed to support longer investigations, concurrent users, reconnects, and horizontal scaling without changing the agent's core model/tool contracts.
