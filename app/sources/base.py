from typing import Any
import httpx
from app.data import REGION


class SourceUnavailableError(Exception):
  """Raised when a monitoring source is unavailable."""


class BaseSimulatorAdapter:
  """Shared HTTP implementation for simulated monitoring sources."""

  source_name: str
  BASE_URL = "http://127.0.0.1:8000"
  ENDPOINTS = {"netscout": "/api/v1/netscout/voice-performance",
               "downdetector": "/api/v1/downdetector/customer-reports",
               "oss": "/api/v1/oss/alarms",
               "changes": "/api/v1/changes/recent",
               "topology": "/api/v1/topology",
               "weather": "/api/v1/weather"}

  async def execute(self, arguments: dict[str, Any]) -> dict[str, Any]:
    region = arguments.get("region", REGION)
    if region != REGION:
      raise ValueError(f"Simulator only supports region: {REGION}")

    endpoint = self.ENDPOINTS.get(self.source_name)
    if endpoint is None:
      raise ValueError(f"No API endpoint configured for: {self.source_name}")

    async with httpx.AsyncClient(base_url=self.BASE_URL, timeout=httpx.Timeout(12.0)) as client:
      response = await client.get(endpoint)
      if response.status_code == 503:
        raise SourceUnavailableError(f"{self.source_name} is unavailable")
      response.raise_for_status()
      result = response.json()

    if not isinstance(result, dict):
      raise ValueError(f"Invalid API response from {self.source_name}")

    observed_at = result.get("observed_at", "unknown")
    result.setdefault("evidence_reference", f"{self.source_name}-{observed_at}")
    return result
