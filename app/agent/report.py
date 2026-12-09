from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class SourceFinding(BaseModel):
  model_config = ConfigDict(extra="forbid")

  source: str = Field(description=("Name of the monitoring source that provided the information, "
                                   "e.g. NETSCOUT, Downdetector, OSS, or network topology."))
  status: str = Field(description="Availability or operational status of the source, e.g. available, unavailable, or degraded.")
  findings: str = Field(description=("Summary of the relevant information returned by the source. "
                                     "Clearly distinguish observed facts from assumptions "
                                     "and indicate when no data is available."))

# TODO: Consider adding fields to fields in next classes

class ContributingFactor(BaseModel):
  model_config = ConfigDict(extra="forbid")

  hypothesis: str
  confidence: Literal["high", "medium", "low"]
  reason: str


class Recommendation(BaseModel):
  model_config = ConfigDict(extra="forbid")

  action: str
  priority: Literal["high", "medium", "low"]


class IncidentAssessment(BaseModel):
  model_config = ConfigDict(extra="forbid")

  incident_status: Literal["normal",
                           "suspected_degradation",
                           "confirmed_degradation",
                           "conflicting_evidence",
                           "insufficient_evidence",
                           "partial_evidence"]
  summary: str
  customer_impact: str
  source_findings: list[SourceFinding]
  correlations: list[str]
  contributing_factors: list[ContributingFactor]
  recommendations: list[Recommendation]
  missing_evidence: list[str]
  start_time: str | None
