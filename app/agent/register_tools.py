from app.agent.registry import Tool, ToolRegistry

from app.sources.netscout import NetScoutAdapter
from app.sources.downdetector import DowndetectorAdapter
from app.sources.oss import OssAdapter
from app.sources.changes import ChangeManagementAdapter
from app.sources.topology import TopologyAdapter
from app.sources.weather import WeatherAdapter


REGION_PARAMETER = {"type": "object",
                    "properties": {
                        "region": {"type": "string",
                                   "description": "Geographic region to investigate",
                                   "enum": ["Lisbon"]}},
                    "required": [],
                    "additionalProperties": False}


def create_tool_registry() -> ToolRegistry:
  registry = ToolRegistry()

  # Instantiate adapters
  netscout = NetScoutAdapter()
  downdetector = DowndetectorAdapter()
  oss = OssAdapter()
  changes = ChangeManagementAdapter()
  topology = TopologyAdapter()
  weather = WeatherAdapter()

  # 1. NETSCOUT
  registry.register(Tool(name="get_voice_performance",
                         description=("Retrieve mobile voice performance KPI from NETSCOUT, including call setup success, "
                                      "call drops, MOS (Mean Opinion Score), jitter and packet loss."),
                         handler=netscout.execute,
                         parameters=REGION_PARAMETER))

  # 2. Downdetector
  registry.register(Tool(name="get_customer_reports",
                         description= "Retrieve customer-reported mobile service issues and report volume trends.",
                         handler=downdetector.execute,
                         parameters=REGION_PARAMETER))

  # 3. OSS / NMS
  registry.register(Tool(name="get_network_alarms",
                         description= "Retrieve active network alarms, their severity, affected elements and descriptions.",
                         handler=oss.execute,
                         parameters=REGION_PARAMETER))

  # 4. Change management
  registry.register(Tool(name="get_recent_changes",
                         description= "Retrieve recent network configuration changes, deployments and maintenance events.",
                         handler=changes.execute,
                         parameters=REGION_PARAMETER))

  # 5. Topology / CMDB
  registry.register(Tool(name="get_network_topology",
                         description= "Retrieve network elements, their operational status and dependencies.",
                         handler=topology.execute,
                         parameters=REGION_PARAMETER))

  # 6. Weather
  registry.register(Tool(name="get_weather_conditions",
                         description= "Retrieve weather conditions and severe weather alerts for the requested region.",
                         handler=weather.execute,
                         parameters=REGION_PARAMETER))

  return registry
