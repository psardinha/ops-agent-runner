import pytest

from unittest.mock import AsyncMock, patch

from httpx import Request, Response

from app.agent.register_tools import create_tool_registry
from app.sources.base import SourceUnavailableError


@pytest.fixture
def registry():
  return create_tool_registry()


def make_response(status_code: int, data: dict, url: str) -> Response:
  """Create an HTTP response with an associated request."""
  return Response(status_code=status_code,
                  json=data,
                  request=Request("GET", url))


def test_all_six_tools_are_registered(registry):
  definitions = registry.definitions()
  tool_names = {tool["name"] for tool in definitions}
  assert tool_names == {"get_voice_performance",
                        "get_customer_reports",
                        "get_network_alarms",
                        "get_recent_changes",
                        "get_network_topology",
                        "get_weather_conditions"}


@pytest.mark.asyncio
async def test_netscout_returns_voice_data(registry):
  url = "http://127.0.0.1:8000/api/v1/netscout/voice-performance"
  response = make_response(200,
                           {"source": "netscout",
                            "status": "available",
                            "data": {"call_setup_success_rate": 99.2,
                                     "call_drop_rate": 0.5,
                                     "average_mos": 4.2}},
                           url)

  with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=response) as mock_get:
    result = await registry.execute("get_voice_performance", {"region": "Lisbon"})

  assert result["source"] == "netscout"
  assert result["status"] == "available"
  assert "call_setup_success_rate" in result["data"]
  mock_get.assert_awaited_once()


@pytest.mark.asyncio
async def test_downdetector_returns_report_spike(registry):
  url = "http://127.0.0.1:8000/api/v1/downdetector/customer-reports"
  response = make_response(200, {"source": "downdetector",
                                 "status": "available",
                                 "data": {"status": "report_spike",
                                          "reports_last_hour": 185,
                                          "reports_previous_hour": 28}},
                           url)

  with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=response) as mock_get:
    result = await registry.execute("get_customer_reports", {"region": "Lisbon"})
    assert result["source"] == "downdetector"
    assert result["status"] == "available"
    assert result["data"]["status"] == "report_spike"
    mock_get.assert_awaited_once()


@pytest.mark.asyncio
async def test_unavailable_source_raises_error(registry):
  url = "http://127.0.0.1:8000/api/v1/netscout/voice-performance"
  response = make_response(503, {"detail": "NETSCOUT unavailable"}, url)

  with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=response) as mock_get:
    with pytest.raises(SourceUnavailableError):
      await registry.execute("get_voice_performance", {"region": "Lisbon"})
    mock_get.assert_awaited_once()


@pytest.mark.asyncio
async def test_invalid_region_is_rejected(registry):
  with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
    with pytest.raises(ValueError):
      await registry.execute("get_voice_performance", {"region": "Porto"})
    mock_get.assert_not_awaited()
