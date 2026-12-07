#!/usr/bin/env python3
"""Weather MCP launcher.

Run:

    python3 app.py

This starts the MCP weather server, connects the MCP client, initializes the
OpenRouter AI engine, serves the FastAPI backend + frontend with Uvicorn and
opens the dashboard in your default browser. Stop it with Ctrl+C.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import logging.handlers
import sys
import webbrowser
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from pydantic import BaseModel, Field

from backend.ai_engine import AIEngine, AIEngineError
from backend.config import PROJECT_ROOT, Settings, get_settings
from backend.mcp_client import MCPClient, MCPClientError
from backend.weather_service import (
    Units,
    WeatherService,
    WeatherServiceError,
)

MCP_SERVER_PATH = PROJECT_ROOT / "weather_mcp_server.py"
FRONTEND_DIR = PROJECT_ROOT / "frontend"
LOG_DIR = PROJECT_ROOT / "logs"

logger = logging.getLogger("weather_mcp")


# ── Logging ─────────────────────────────────────────────────────────


def configure_logging(level: str) -> None:
    """Console + rotating file logging. API keys are never logged."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    numeric_level = getattr(logging, (level or "INFO").upper(), logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    )

    root = logging.getLogger()
    root.setLevel(numeric_level)
    root.handlers.clear()

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    root.addHandler(console)

    file_handler = logging.handlers.RotatingFileHandler(
        LOG_DIR / "weather_mcp.log",
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # httpx logs full request URLs at INFO, which would include the OWM appid.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


# ── API models ──────────────────────────────────────────────────────


class ChatRequest(BaseModel):
    session_id: str = Field(
        default="default",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9_.:-]+$",
    )
    message: str = Field(min_length=1, max_length=4000)
    units: Units = "metric"


# ── FastAPI application ────────────────────────────────────────────


def _weather_error(exc: WeatherServiceError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


def create_app(
    settings: Settings,
    mcp_client: MCPClient,
    ai_engine: AIEngine,
    weather_service: WeatherService,
) -> FastAPI:
    app = FastAPI(
        title="Weather MCP",
        version="1.0.0",
        description="MCP-powered weather dashboard with an OpenRouter chat assistant.",
    )

    # ── Health ────────────────────────────────────────────────
    @app.get("/api/v1/health/")
    async def health() -> dict[str, Any]:
        return {
            "success": True,
            "status": "ok",
            "services": {
                "mcp_connected": True,
                "mcp_tools": mcp_client.tool_names(),
                **settings.public_status(),
            },
        }

    # ── Chat ──────────────────────────────────────────────────
    @app.post("/api/v1/chat/")
    async def chat(payload: ChatRequest) -> dict[str, Any]:
        try:
            result = await ai_engine.chat(
                payload.session_id, payload.message, units=payload.units
            )
        except AIEngineError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"success": True, **result}

    # ── Weather REST endpoints ────────────────────────────────
    @app.get("/api/v1/weather/current/")
    async def weather_current(
        city: str = Query(..., min_length=1, max_length=120),
        country_code: str | None = Query(default=None, max_length=2),
        units: Units = Query(default="metric"),
    ) -> dict[str, Any]:
        try:
            weather = await weather_service.current(
                city, country_code=country_code, units=units
            )
        except WeatherServiceError as exc:
            raise _weather_error(exc) from exc
        return {"success": True, "weather": weather}

    @app.get("/api/v1/weather/forecast/")
    async def weather_forecast(
        city: str = Query(..., min_length=1, max_length=120),
        country_code: str | None = Query(default=None, max_length=2),
        days: int = Query(default=3, ge=1, le=7),
        units: Units = Query(default="metric"),
    ) -> dict[str, Any]:
        try:
            forecast = await weather_service.forecast(
                city, country_code=country_code, days=days, units=units
            )
        except WeatherServiceError as exc:
            raise _weather_error(exc) from exc
        return {"success": True, "forecast": forecast}

    @app.get("/api/v1/weather/compare/")
    async def weather_compare(
        cities: str = Query(
            ...,
            min_length=1,
            max_length=500,
            description="Comma-separated city names, e.g. Kathmandu,Pokhara",
        ),
        units: Units = Query(default="metric"),
    ) -> dict[str, Any]:
        city_list = [city.strip() for city in cities.split(",") if city.strip()]
        if not city_list:
            raise HTTPException(status_code=400, detail="At least one city is required.")
        try:
            results = await weather_service.compare(city_list, units=units)
        except WeatherServiceError as exc:
            raise _weather_error(exc) from exc
        return {"success": True, "results": results}

    # ── Frontend ──────────────────────────────────────────────
    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
    return app


# ── Launcher ───────────────────────────────────────────────────────


async def _open_browser_when_ready(server: uvicorn.Server, url: str) -> None:
    while not server.started:
        await asyncio.sleep(0.1)
    try:
        opened = await asyncio.to_thread(webbrowser.open, url)
    except Exception:  # pragma: no cover - browser is best effort
        opened = False
    if opened:
        logger.info("Opened %s in the default browser.", url)
    else:
        logger.warning("Could not open a browser automatically. Visit %s", url)


async def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)

    if not MCP_SERVER_PATH.exists():
        raise RuntimeError(f"MCP server script not found: {MCP_SERVER_PATH}")

    logger.info("Starting Weather MCP at %s", settings.browser_url)
    if not settings.openweather_configured:
        logger.warning(
            "OPENWEATHER_API_KEY is missing - weather tools will return errors until it is set."
        )
    if not settings.openrouter_configured:
        logger.warning(
            "OPENROUTER_API_KEY is missing - chat will not work until it is set."
        )

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(MCP_SERVER_PATH)],
        cwd=str(PROJECT_ROOT),
        env=None,  # inherit the current environment
    )

    logger.info("Starting MCP weather server subprocess...")
    try:
        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                mcp_client = MCPClient(session, call_timeout=settings.mcp_call_timeout)
                tools = await mcp_client.discover_tools()
                if not tools:
                    raise RuntimeError("The MCP server started but exposed no tools.")
                logger.info(
                    "MCP ready with %d tool(s): %s",
                    len(tools),
                    ", ".join(tool.name for tool in tools),
                )

                ai_engine = AIEngine(settings, mcp_client)
                weather_service = WeatherService(
                    api_key=settings.openweather_api_key,
                    timeout=settings.request_timeout,
                    base_url=settings.openweather_base_url,
                    cache_ttl=settings.weather_cache_ttl,
                )
                app = create_app(settings, mcp_client, ai_engine, weather_service)

                config = uvicorn.Config(
                    app,
                    host=settings.host,
                    port=settings.port,
                    log_level=settings.log_level.lower(),
                    access_log=False,
                )
                server = uvicorn.Server(config)
                browser_task = asyncio.create_task(
                    _open_browser_when_ready(server, settings.browser_url)
                )
                try:
                    await server.serve()
                finally:
                    browser_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await browser_task

                if not server.started:
                    raise RuntimeError(
                        f"Could not start the web server on {settings.host}:{settings.port}. "
                        "Is the port already in use?"
                    )
    except (MCPClientError, RuntimeError):
        raise
    except Exception as exc:
        raise RuntimeError(
            f"Failed to start the MCP weather server: {_root_cause(exc)}"
        ) from exc

    logger.info("Weather MCP stopped.")


def _root_cause(exc: BaseException) -> str:
    """Unwrap exception groups (anyio/MCP) to the most useful message."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return str(exc) or type(exc).__name__


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("Interrupted by user.")
    except Exception as exc:
        logger.error("Startup failed: %s", exc)
        print(f"Startup failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
