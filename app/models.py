from datetime import datetime, timezone
from typing import Any
from pydantic import BaseModel


class SourceResponse(BaseModel):
  source: str
  status: str
  region: str
  observed_at: datetime
  data: dict[str, Any]


class ScenarioResponse(BaseModel):
  scenario: str
  message: str


class OutageRequest(BaseModel):
  enabled: bool
