import asyncio
from fastapi import APIRouter, HTTPException

from app.data import simulator, REGION, now
from app.models import SourceResponse, ScenarioResponse, OutageRequest


router = APIRouter(prefix="/api/v1", tags=["Monitoring Sources"])


def read_source(source: str) -> SourceResponse:
  if not simulator.is_available(source):
    raise HTTPException(status_code=503,
                        detail={"source": source,
                                "status": "unavailable",
                                "error": "simulated_source_outage"})
  return SourceResponse(source=source,
                        status="available",
                        region=REGION,
                        observed_at=now(),
                        data=simulator.get_data(source))


# 1. NETSCOUT
@router.get("/netscout/voice-performance", response_model=SourceResponse)
async def get_voice_performance():
  # print("Simulating NETSCOUT latency of 10 seconds...", flush=True)
  # await asyncio.sleep(10)  # Simulate 10 seconds of latency
  # print("NETSCOUT latency of 10 second completed", flush=True)
  return read_source("netscout")


# 2. Downdetector
@router.get("/downdetector/customer-reports", response_model=SourceResponse)
async def get_customer_reports():
  return read_source("downdetector")


# 3. OSS / NMS
@router.get("/oss/alarms", response_model=SourceResponse)
async def get_network_alarms():
  return read_source("oss")


# 4. Change management
@router.get("/changes/recent", response_model=SourceResponse)
async def get_recent_changes():
  return read_source("changes")


# 5. Topology / CMDB
@router.get("/topology", response_model=SourceResponse)
async def get_network_topology():
  return read_source("topology")


# 6. Weather / external events
@router.get("/weather", response_model=SourceResponse)
async def get_weather():
  return read_source("weather")


# Simulator configuration endpoints for testing and demonstration purposes

@router.post("/simulator/scenarios/{scenario}")
async def set_scenario(scenario: str):
  try:
    simulator.set_scenario(scenario)
  except ValueError as exc:
    raise HTTPException(status_code=400, detail=str(exc))
  return ScenarioResponse(scenario=scenario, message="Scenario activated successfully")


@router.put("/simulator/outages/{source}")
async def set_source_outage(source: str, request: OutageRequest):
  valid_sources = {"netscout", "downdetector", "oss", "changes", "topology", "weather"}
  if source not in valid_sources:
    raise HTTPException(status_code=404, detail="Unknown source")
  simulator.set_outage(source, request.enabled)
  return {"source": source, "outage_enabled": request.enabled}
