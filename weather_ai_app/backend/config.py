"""Application configuration loaded from environment variables / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

load_dotenv(ENV_FILE)


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name, default)
    return (value or "").strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Runtime settings. API keys are excluded from ``repr`` on purpose."""

    openrouter_api_key: str = field(default_factory=lambda: _env("OPENROUTER_API_KEY"), repr=False)
    openrouter_model: str = field(default_factory=lambda: _env("OPENROUTER_MODEL", "openai/gpt-4o-mini"))
    openrouter_base_url: str = field(
        default_factory=lambda: _env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    )
    openweather_api_key: str = field(default_factory=lambda: _env("OPENWEATHER_API_KEY"), repr=False)
    openweather_base_url: str = field(
        default_factory=lambda: _env(
            "OPENWEATHER_BASE_URL", "https://api.openweathermap.org"
        ).rstrip("/")
    )
    host: str = field(default_factory=lambda: _env("HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _env_int("PORT", 8000))
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO").upper())
    request_timeout: float = field(default_factory=lambda: _env_float("REQUEST_TIMEOUT", 20.0))
    mcp_call_timeout: float = field(default_factory=lambda: _env_float("MCP_CALL_TIMEOUT", 30.0))
    max_tool_iterations: int = field(default_factory=lambda: max(1, _env_int("MAX_TOOL_ITERATIONS", 5)))
    weather_cache_ttl: float = field(default_factory=lambda: _env_float("WEATHER_CACHE_TTL", 600.0))

    @property
    def openrouter_configured(self) -> bool:
        return bool(self.openrouter_api_key)

    @property
    def openweather_configured(self) -> bool:
        return bool(self.openweather_api_key)

    @property
    def browser_host(self) -> str:
        """Host to use in the browser URL (0.0.0.0 is not browsable)."""
        return "127.0.0.1" if self.host in {"0.0.0.0", "::"} else self.host

    @property
    def browser_url(self) -> str:
        return f"http://{self.browser_host}:{self.port}"

    def public_status(self) -> dict[str, bool | str | int]:
        """Non-sensitive configuration summary safe for the frontend."""
        return {
            "openrouter_configured": self.openrouter_configured,
            "openweather_configured": self.openweather_configured,
            "model": self.openrouter_model,
            "max_tool_iterations": self.max_tool_iterations,
            "weather_cache_ttl": self.weather_cache_ttl,
        }


_settings: Settings | None = None


def get_settings() -> Settings:
    """Return the process-wide settings singleton."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
