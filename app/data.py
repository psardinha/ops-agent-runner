from datetime import datetime, timezone
from typing import Any


REGION = "Lisbon"
SCENARIOS = {"normal", "voice-degradation", "conflicting-evidence"}


def now():
  return datetime.now(timezone.utc)


class SimulatorState:

  def __init__(self):
    self.scenario = "normal"
    self.outages: set[str] = set()

  def set_scenario(self, scenario: str):
    if scenario not in SCENARIOS:
      raise ValueError(f"Unknown scenario: {scenario}")
    self.scenario = scenario
    self.outages.clear()

  def set_outage(self, source: str, enabled: bool):
    if enabled:
      self.outages.add(source)
    else:
      self.outages.discard(source)

  def is_available(self, source: str) -> bool:
    return source not in self.outages

  def get_data(self, source: str) -> dict[str, Any]:

    # NETSCOUT: Voice performance monitoring
    if source == "netscout":
      if self.scenario == "voice-degradation":
        return {"call_setup_success_rate": 82.4,
                "call_drop_rate": 8.7,
                "average_mos": 2.8,
                "average_jitter_ms": 42,
                "packet_loss_percent": 4.5,
                "status": "degraded"}

      if self.scenario == "conflicting-evidence":
        return {"call_setup_success_rate": 98.9,
                "call_drop_rate": 0.8,
                "average_mos": 4.1,
                "average_jitter_ms": 8,
                "packet_loss_percent": 0.2,
                "status": "normal"}

      return {"call_setup_success_rate": 99.2,
              "call_drop_rate": 0.5,
              "average_mos": 4.2,
              "average_jitter_ms": 7,
              "packet_loss_percent": 0.1,
              "status": "normal"}

    # DOWNDETECTOR: Customer reports
    if source == "downdetector":
      if self.scenario in {"voice-degradation", "conflicting-evidence"}:
        return {"reports_last_hour": 185,
                "reports_previous_hour": 28,
                "report_increase_percent": 560.7,
                "main_categories": ["Mobile calls", "Voice quality", "Call connection"],
                "status": "report_spike"}
      return {"reports_last_hour": 12,
              "reports_previous_hour": 10,
              "report_increase_percent": 20.0,
              "main_categories": ["Mobile calls"],
              "status": "normal"}

    # OSS/NMS: Network alarms
    if source == "oss":
      if self.scenario == "voice-degradation":
        return {"alarms": [{"element": "IMS-SBC-01",
                            "severity": "critical",
                            "description": "Elevated SIP session failures"},
                           {"element": "IMS-SCSCF-02",
                            "severity": "major",
                            "description": "Increased registration failures"}],
                "status": "alarms_detected",
            }
      return {"alarms": [], "status": "normal"}

    # CHANGE MANAGEMENT
    if source == "changes":
      if self.scenario == "voice-degradation":
        return {"changes": [{"change_id": "CHG-2026-1042",
                             "component": "IMS-SBC-01",
                             "type": "configuration_change",
                             "description": "SIP routing configuration update",
                             "status": "completed",
                             "time": "2026-12-08T17:45:00Z"}]}
      return {"changes": []}

    # TOPOLOGY / CMDB (e.g. ServiceNow Configuration Management DB)
    if source == "topology":
      return {"elements": [{"id": "IMS-SBC-01",
                            "type": "Session Border Controller",
                            "region": REGION,
                            "status": "degraded" if self.scenario == "voice-degradation" else "operational"},
                           {"id": "IMS-SCSCF-02",
                            "type": "Serving Call Session Control Function",
                            "region": REGION,
                            "status": "operational"}],
              "dependencies": [# IMS-SBC-01 is connected to IMS-SCSCF-02 through SIP signalling
                               {"from": "IMS-SBC-01",
                                "to": "IMS-SCSCF-02",
                                "relationship": "SIP signalling"}]}

    # WEATHER / EXTERNAL EVENTS
    if source == "weather":
      return {"condition": "Clear",
              "temperature_celsius": 17,
              "severe_weather_alert": False,
              "description": "No significant weather event reported"}
    raise ValueError(f"Unknown source: {source}")


simulator = SimulatorState()
