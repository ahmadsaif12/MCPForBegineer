#!/usr/bin/env python3
"""MCP weather server.

Exposes real OpenWeatherMap data through the Model Context Protocol using the
official Python MCP SDK (FastMCP). Run directly for stdio transport:

    python weather_mcp_server.py

The server is normally started and managed by ``app.py``.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Literal

# Allow `import backend` when this file is executed as a script.
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# httpx logs full request URLs at INFO, which would include the OWM appid.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

from mcp.server.fastmcp import FastMCP  # noqa: E402

from backend.config import get_settings  # noqa: E402
from backend.weather_service import WeatherService, WeatherServiceError  # noqa: E402

mcp = FastMCP(
    "weather",
    instructions=(
        "Weather tools backed by the live OpenWeatherMap API. "
        "Never invent weather values; always call a tool first."
    ),
)

_settings = get_settings()
_service = WeatherService(
    api_key=_settings.openweather_api_key,
    timeout=_settings.request_timeout,
    base_url=_settings.openweather_base_url,
    cache_ttl=_settings.weather_cache_ttl,
)

Units = Literal["metric", "imperial", "standard"]


def _failure(exc: WeatherServiceError) -> dict[str, Any]:
    return {
        "success": False,
        "error": str(exc),
        "error_type": type(exc).__name__,
    }


@mcp.tool()
async def get_current_weather(
    city: str,
    country_code: str | None = None,
    units: Units = "metric",
) -> dict[str, Any]:
    """Get current weather conditions for a city.

    Args:
        city: City name, e.g. "Kathmandu".
        country_code: Optional two-letter ISO country code, e.g. "NP".
        units: "metric" (°C, m/s), "imperial" (°F, mph) or "standard" (K).
    """
    try:
        data = await _service.current(city, country_code=country_code, units=units)
    except WeatherServiceError as exc:
        return _failure(exc)
    return {"success": True, "type": "current", "data": data}


@mcp.tool()
async def get_weather_forecast(
    city: str,
    country_code: str | None = None,
    days: int = 3,
    units: Units = "metric",
) -> dict[str, Any]:
    """Get a multi-day weather forecast for a city (3-hour steps, 1-5 days).

    Args:
        city: City name, e.g. "Delhi".
        country_code: Optional two-letter ISO country code, e.g. "IN".
        days: Forecast duration in days, between 1 and 7. Days 6-7 require
            OpenWeatherMap One Call 3.0; otherwise 5 days are returned with a note.
        units: "metric", "imperial" or "standard".
    """
    try:
        data = await _service.forecast(
            city, country_code=country_code, days=days, units=units
        )
    except WeatherServiceError as exc:
        return _failure(exc)
    return {"success": True, "type": "forecast", "data": data}


@mcp.tool()
async def compare_cities_weather(
    cities: list[str],
    units: Units = "metric",
) -> dict[str, Any]:
    """Compare current weather for several cities at once.

    Args:
        cities: List of city names, e.g. ["Kathmandu", "Pokhara"].
        units: "metric", "imperial" or "standard".
    """
    try:
        data = await _service.compare(cities, units=units)
    except WeatherServiceError as exc:
        return _failure(exc)
    return {"success": True, "type": "comparison", "data": data}


@mcp.tool()
async def get_city_coordinates(
    city: str,
    country_code: str | None = None,
) -> dict[str, Any]:
    """Resolve a city name to latitude/longitude and country.

    Args:
        city: City name, e.g. "Pokhara".
        country_code: Optional two-letter ISO country code, e.g. "NP".
    """
    try:
        data = await _service.geocode(city, country_code)
    except WeatherServiceError as exc:
        return _failure(exc)
    return {"success": True, "type": "location", "data": data}


@mcp.tool()
async def get_weather_by_coordinates(
    latitude: float,
    longitude: float,
    units: Units = "metric",
) -> dict[str, Any]:
    """Get current weather for exact coordinates.

    Args:
        latitude: Latitude between -90 and 90.
        longitude: Longitude between -180 and 180.
        units: "metric", "imperial" or "standard".
    """
    try:
        data = await _service.current_by_coordinates(latitude, longitude, units=units)
    except WeatherServiceError as exc:
        return _failure(exc)
    return {"success": True, "type": "current", "data": data}


if __name__ == "__main__":
    mcp.run(transport="stdio")
