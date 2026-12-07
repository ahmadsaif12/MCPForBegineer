from __future__ import annotations

import asyncio
import copy
import logging
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Sequence

import httpx

logger = logging.getLogger(__name__)

GEOCODING_PATH = "/geo/1.0/direct"
CURRENT_WEATHER_PATH = "/data/2.5/weather"
FORECAST_PATH = "/data/2.5/forecast"
ONECALL_PATH = "/data/3.0/onecall"
DEFAULT_BASE_URL = "https://api.openweathermap.org"

Units = Literal["metric", "imperial", "standard"]
VALID_UNITS: tuple[str, ...] = ("metric", "imperial", "standard")
TEMPERATURE_UNIT = {"metric": "°C", "imperial": "°F", "standard": "K"}
WIND_SPEED_UNIT = {"metric": "m/s", "imperial": "mph", "standard": "m/s"}
MAX_COMPARE_CITIES = 10
MAX_FORECAST_DAYS = 7  # 6-7 days need the One Call 3.0 endpoint
FREE_FORECAST_DAYS = 5  # limit of the free 5-day/3-hour forecast endpoint


class WeatherServiceError(Exception):
    """Base class for weather failures that are safe to show to users."""

    status_code = 502


class MissingAPIKeyError(WeatherServiceError):
    status_code = 503


class InvalidArgumentError(WeatherServiceError):
    status_code = 400


class InvalidUnitsError(InvalidArgumentError):
    pass


class CityNotFoundError(WeatherServiceError):
    status_code = 404


class WeatherRateLimitError(WeatherServiceError):
    status_code = 429


class WeatherTimeoutError(WeatherServiceError):
    status_code = 504


class WeatherProviderError(WeatherServiceError):
    status_code = 502


class TTLCache:
    """Small in-memory cache: entries expire after ``ttl`` seconds.

    Live weather can change, so entries are short-lived; identical requests
    within the TTL reuse the last fetched response instead of hitting the API.
    Only successful responses are cached.
    """

    def __init__(self, ttl: float, max_entries: int = 256) -> None:
        self._ttl = max(0.0, ttl)
        self._max_entries = max_entries
        self._data: dict[str, tuple[float, Any]] = {}

    @property
    def ttl(self) -> float:
        return self._ttl

    def get(self, key: str) -> Any | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires_at, value = item
        if time.monotonic() >= expires_at:
            self._data.pop(key, None)
            return None
        return copy.deepcopy(value)

    def set(self, key: str, value: Any) -> None:
        if self._ttl <= 0:
            return
        now = time.monotonic()
        if len(self._data) >= self._max_entries:
            # Drop expired entries first, then the oldest one.
            expired = [k for k, (exp, _) in self._data.items() if now >= exp]
            for k in expired:
                self._data.pop(k, None)
            if len(self._data) >= self._max_entries:
                oldest = min(self._data, key=lambda k: self._data[k][0])
                self._data.pop(oldest, None)
        self._data[key] = (now + self._ttl, copy.deepcopy(value))

    def clear(self) -> None:
        self._data.clear()

    def stats(self) -> dict[str, Any]:
        now = time.monotonic()
        alive = sum(1 for exp, _ in self._data.values() if now < exp)
        return {"entries": alive, "ttl_seconds": self._ttl}


def _local_iso(timestamp: int | float | None, tz_offset_seconds: int) -> str | None:
    """Convert a UTC timestamp to the location's local ISO time."""
    if timestamp is None:
        return None
    tz = timezone(timedelta(seconds=tz_offset_seconds))
    return datetime.fromtimestamp(timestamp, tz=tz).isoformat(timespec="minutes")


class WeatherService:
    """Thin, validated wrapper around the OpenWeatherMap REST API."""

    def __init__(
        self,
        api_key: str,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
        base_url: str = DEFAULT_BASE_URL,
        cache_ttl: float = 600.0,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._timeout = timeout
        self._transport = transport  # injectable for tests
        self._base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._cache = TTLCache(ttl=cache_ttl) if cache_ttl > 0 else None

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    @property
    def cache(self) -> TTLCache | None:
        return self._cache

    async def _cached(self, key: str, factory: Any) -> Any:
        """Return a cached value when fresh, otherwise fetch and cache it."""
        if self._cache is not None:
            cached = self._cache.get(key)
            if cached is not None:
                logger.debug("Weather cache hit: %s", key)
                return cached
        value = await factory()
        if self._cache is not None:
            self._cache.set(key, value)
        return value

    # ── HTTP plumbing ────────────────────────────────────────────────

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    def _require_key(self) -> None:
        if not self._api_key:
            raise MissingAPIKeyError(
                "OPENWEATHER_API_KEY is not configured. Add it to the .env file and restart."
            )

    @staticmethod
    def _validate_units(units: str) -> None:
        if units not in VALID_UNITS:
            raise InvalidUnitsError(
                f"Unsupported units '{units}'. Use one of: {', '.join(VALID_UNITS)}."
            )

    @staticmethod
    def _validate_coordinates(latitude: float, longitude: float) -> None:
        try:
            lat = float(latitude)
            lon = float(longitude)
        except (TypeError, ValueError) as exc:
            raise InvalidArgumentError("Latitude and longitude must be numbers.") from exc
        if not -90 <= lat <= 90:
            raise InvalidArgumentError("Latitude must be between -90 and 90.")
        if not -180 <= lon <= 180:
            raise InvalidArgumentError("Longitude must be between -180 and 180.")

    async def _get_json(self, url: str, params: dict[str, Any]) -> Any:
        self._require_key()
        try:
            async with self._client() as client:
                response = await client.get(url, params={**params, "appid": self._api_key})
        except httpx.TimeoutException as exc:
            raise WeatherTimeoutError("OpenWeatherMap did not respond in time.") from exc
        except httpx.HTTPError as exc:
            raise WeatherProviderError("Could not reach OpenWeatherMap.") from exc

        if response.status_code == 401:
            raise MissingAPIKeyError(
                "OpenWeatherMap rejected the API key (401). Check OPENWEATHER_API_KEY."
            )
        if response.status_code == 404:
            raise CityNotFoundError("The requested city or coordinates were not found.")
        if response.status_code == 429:
            raise WeatherRateLimitError(
                "OpenWeatherMap rate limit reached. Try again in a moment."
            )
        if response.status_code >= 400:
            raise WeatherProviderError(
                f"OpenWeatherMap request failed with status {response.status_code}."
            )
        try:
            return response.json()
        except ValueError as exc:
            raise WeatherProviderError("OpenWeatherMap returned an invalid response.") from exc

    # ── Public API ──────────────────────────────────────────────────

    async def geocode(self, city: str, country_code: str | None = None) -> dict[str, Any]:
        """Resolve a city name to coordinates using the Geocoding API."""
        city = (city or "").strip()
        if not city:
            raise InvalidArgumentError("A city name is required.")
        if len(city) > 120:
            raise InvalidArgumentError("City name is too long.")

        query = city
        if country_code:
            cc = country_code.strip().upper()
            if len(cc) != 2 or not cc.isalpha():
                raise InvalidArgumentError(
                    "country_code must be a two-letter ISO code, e.g. NP."
                )
            query = f"{city},{cc}"

        async def fetch() -> dict[str, Any]:
            data = await self._get_json(
                f"{self._base_url}{GEOCODING_PATH}", {"q": query, "limit": 1}
            )
            if not isinstance(data, list) or not data:
                raise CityNotFoundError(f"City '{city}' was not found.")
            match = data[0]
            return {
                "city": match.get("name", city),
                "state": match.get("state"),
                "country": match.get("country", ""),
                "latitude": match.get("lat"),
                "longitude": match.get("lon"),
            }

        return await self._cached(f"geo:{query.lower()}", fetch)

    async def current(
        self,
        city: str,
        country_code: str | None = None,
        units: str = "metric",
    ) -> dict[str, Any]:
        """Current conditions for a city name."""
        location = await self.geocode(city, country_code)
        return await self.current_by_coordinates(
            location["latitude"], location["longitude"], units=units, location=location
        )

    async def current_by_coordinates(
        self,
        latitude: float,
        longitude: float,
        units: str = "metric",
        location: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Current conditions for coordinates."""
        self._validate_units(units)
        self._validate_coordinates(latitude, longitude)
        async def fetch() -> dict[str, Any]:
            data = await self._get_json(
                f"{self._base_url}{CURRENT_WEATHER_PATH}",
                {"lat": latitude, "lon": longitude, "units": units},
            )
            weather = self._format_current(data, units)
            if location:
                weather["country"] = weather.get("country") or location.get("country")
                weather["state"] = location.get("state")
            return weather

        key = f"current:{float(latitude):.3f}:{float(longitude):.3f}:{units}"
        return await self._cached(key, fetch)

    async def forecast(
        self,
        city: str,
        country_code: str | None = None,
        days: int = 3,
        units: str = "metric",
    ) -> dict[str, Any]:
        """Multi-day forecast for a city name."""
        location = await self.geocode(city, country_code)
        return await self.forecast_by_coordinates(
            location["latitude"], location["longitude"], days=days, units=units, location=location
        )

    async def forecast_by_coordinates(
        self,
        latitude: float,
        longitude: float,
        days: int = 3,
        units: str = "metric",
        location: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Multi-day forecast for coordinates (up to 7 days)."""
        self._validate_units(units)
        self._validate_coordinates(latitude, longitude)
        try:
            days = int(days)
        except (TypeError, ValueError) as exc:
            raise InvalidArgumentError("days must be an integer between 1 and 7.") from exc
        if not 1 <= days <= MAX_FORECAST_DAYS:
            raise InvalidArgumentError("days must be between 1 and 7.")

        key = f"forecast:{float(latitude):.3f}:{float(longitude):.3f}:{days}:{units}"
        return await self._cached(
            key,
            lambda: self._forecast_uncached(latitude, longitude, days, units, location),
        )

    async def _forecast_uncached(
        self,
        latitude: float,
        longitude: float,
        days: int,
        units: str,
        location: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if days > FREE_FORECAST_DAYS:
            try:
                return await self._forecast_onecall(
                    latitude, longitude, days, units, location
                )
            except WeatherServiceError as exc:
                logger.info(
                    "One Call forecast unavailable (%s); falling back to 5 days.", exc
                )
        result = await self._forecast_free(latitude, longitude, days, units, location)
        if days > FREE_FORECAST_DAYS:
            result["requested_days"] = days
            result["note"] = (
                "The OpenWeatherMap plan does not provide daily forecasts beyond 5 days "
                "(One Call 3.0 is required), so this forecast covers 5 days."
            )
        return result

    async def _forecast_free(
        self,
        latitude: float,
        longitude: float,
        days: int,
        units: str,
        location: dict[str, Any] | None,
    ) -> dict[str, Any]:
        effective_days = min(days, FREE_FORECAST_DAYS)
        data = await self._get_json(
            f"{self._base_url}{FORECAST_PATH}",
            {"lat": latitude, "lon": longitude, "units": units},
        )
        city_info = data.get("city") or {}
        tz_offset = city_info.get("timezone", 0) or 0
        cutoff = datetime.now(timezone.utc).timestamp() + effective_days * 86400

        entries: list[dict[str, Any]] = []
        per_day: dict[str, dict[str, Any]] = {}
        for item in data.get("list") or []:
            timestamp = item.get("dt")
            if timestamp is None or timestamp > cutoff:
                continue
            local_dt = datetime.fromtimestamp(
                timestamp, tz=timezone(timedelta(seconds=tz_offset))
            )
            main = item.get("main") or {}
            wind = item.get("wind") or {}
            description = ((item.get("weather") or [{}])[0]).get("description")
            entry = {
                "datetime": local_dt.isoformat(timespec="minutes"),
                "date": local_dt.date().isoformat(),
                "temperature": main.get("temp"),
                "feels_like": main.get("feels_like"),
                "description": description,
                "humidity": main.get("humidity"),
                "wind_speed": wind.get("speed"),
                "rain_probability": item.get("pop"),
                "rain_mm": (item.get("rain") or {}).get("3h"),
            }
            entries.append(entry)

            bucket = per_day.setdefault(
                entry["date"],
                {
                    "temperatures": [],
                    "humidity": [],
                    "wind_speed": [],
                    "rain_probability": [],
                    "descriptions": [],
                },
            )
            if entry["temperature"] is not None:
                bucket["temperatures"].append(entry["temperature"])
            if entry["humidity"] is not None:
                bucket["humidity"].append(entry["humidity"])
            if entry["wind_speed"] is not None:
                bucket["wind_speed"].append(entry["wind_speed"])
            if entry["rain_probability"] is not None:
                bucket["rain_probability"].append(entry["rain_probability"])
            if description:
                bucket["descriptions"].append(description)

        daily: list[dict[str, Any]] = []
        for day, bucket in per_day.items():
            temps = bucket["temperatures"]
            humidity = bucket["humidity"]
            wind = bucket["wind_speed"]
            rain = bucket["rain_probability"]
            descriptions = bucket["descriptions"]
            daily.append(
                {
                    "date": day,
                    "temp_min": min(temps) if temps else None,
                    "temp_max": max(temps) if temps else None,
                    "humidity_avg": round(sum(humidity) / len(humidity), 1) if humidity else None,
                    "wind_speed_avg": round(sum(wind) / len(wind), 1) if wind else None,
                    "rain_probability_max": max(rain) if rain else None,
                    "description": Counter(descriptions).most_common(1)[0][0]
                    if descriptions
                    else None,
                }
            )

        return {
            "city": city_info.get("name") or (location or {}).get("city"),
            "country": city_info.get("country") or (location or {}).get("country"),
            "coordinates": {"latitude": latitude, "longitude": longitude},
            "days": effective_days,
            "temperature_unit": TEMPERATURE_UNIT[units],
            "wind_speed_unit": WIND_SPEED_UNIT[units],
            "source": "5-day/3-hour forecast",
            "daily": daily[:effective_days],
            "entries": entries,
        }

    async def _forecast_onecall(
        self,
        latitude: float,
        longitude: float,
        days: int,
        units: str,
        location: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Daily forecast from One Call 3.0 (needed for 6-7 days)."""
        data = await self._get_json(
            f"{self._base_url}{ONECALL_PATH}",
            {
                "lat": latitude,
                "lon": longitude,
                "units": units,
                "exclude": "current,minutely,hourly,alerts",
            },
        )
        tz_offset = data.get("timezone_offset", 0) or 0
        daily_raw = (data.get("daily") or [])[:days]
        if not daily_raw:
            raise WeatherProviderError("OpenWeatherMap returned no daily forecast data.")

        daily: list[dict[str, Any]] = []
        entries: list[dict[str, Any]] = []
        for item in daily_raw:
            local_dt = datetime.fromtimestamp(
                item.get("dt", 0), tz=timezone(timedelta(seconds=tz_offset))
            )
            temp = item.get("temp") or {}
            description = ((item.get("weather") or [{}])[0]).get("description")
            day = {
                "date": local_dt.date().isoformat(),
                "temp_min": temp.get("min"),
                "temp_max": temp.get("max"),
                "humidity_avg": item.get("humidity"),
                "wind_speed_avg": (item.get("wind") or {}).get("speed"),
                "rain_probability_max": item.get("pop"),
                "description": description,
            }
            daily.append(day)
            entries.append(
                {
                    "datetime": local_dt.isoformat(timespec="minutes"),
                    "date": day["date"],
                    "temperature": temp.get("day"),
                    "feels_like": (item.get("feels_like") or {}).get("day"),
                    "description": description,
                    "humidity": item.get("humidity"),
                    "wind_speed": (item.get("wind") or {}).get("speed"),
                    "rain_probability": item.get("pop"),
                    "rain_mm": item.get("rain"),
                }
            )

        return {
            "city": (location or {}).get("city"),
            "country": (location or {}).get("country"),
            "coordinates": {"latitude": latitude, "longitude": longitude},
            "days": len(daily),
            "temperature_unit": TEMPERATURE_UNIT[units],
            "wind_speed_unit": WIND_SPEED_UNIT[units],
            "source": "One Call 3.0 daily forecast",
            "daily": daily,
            "entries": entries,
        }

    async def compare(self, cities: Sequence[str], units: str = "metric") -> list[dict[str, Any]]:
        """Current conditions for several cities at once.

        A failing city does not abort the comparison; its entry contains an
        ``error`` field instead.
        """
        self._validate_units(units)
        cleaned = [city.strip() for city in cities if city and city.strip()]
        if not cleaned:
            raise InvalidArgumentError("At least one city is required.")
        if len(cleaned) > MAX_COMPARE_CITIES:
            raise InvalidArgumentError(
                f"At most {MAX_COMPARE_CITIES} cities can be compared at once."
            )

        async def fetch(city: str) -> dict[str, Any]:
            try:
                weather = await self.current(city, units=units)
                return {**weather, "success": True}
            except WeatherServiceError as exc:
                return {
                    "city": city,
                    "success": False,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                }

        return list(await asyncio.gather(*(fetch(city) for city in cleaned)))

    # ── Formatting ─────────────────────────────────────────────────

    @staticmethod
    def _format_current(data: dict[str, Any], units: str) -> dict[str, Any]:
        main = data.get("main") or {}
        wind = data.get("wind") or {}
        sys = data.get("sys") or {}
        condition = (data.get("weather") or [{}])[0]
        tz_offset = data.get("timezone", 0) or 0
        return {
            "city": data.get("name"),
            "country": sys.get("country"),
            "coordinates": {
                "latitude": (data.get("coord") or {}).get("lat"),
                "longitude": (data.get("coord") or {}).get("lon"),
            },
            "temperature": main.get("temp"),
            "feels_like": main.get("feels_like"),
            "temp_min": main.get("temp_min"),
            "temp_max": main.get("temp_max"),
            "temperature_unit": TEMPERATURE_UNIT[units],
            "description": condition.get("description"),
            "condition": condition.get("main"),
            "icon": condition.get("icon"),
            "humidity": main.get("humidity"),
            "pressure": main.get("pressure"),
            "wind_speed": wind.get("speed"),
            "wind_speed_unit": WIND_SPEED_UNIT[units],
            "wind_direction": wind.get("deg"),
            "clouds": (data.get("clouds") or {}).get("all"),
            "sunrise": _local_iso(sys.get("sunrise"), tz_offset),
            "sunset": _local_iso(sys.get("sunset"), tz_offset),
            "observed_at": _local_iso(data.get("dt"), tz_offset),
        }
