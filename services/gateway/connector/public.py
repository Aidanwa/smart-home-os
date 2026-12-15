"""The internet-facing listener for the Claude connector, behind Tailscale Funnel.

A second, separate app in the gateway process, on its own port (MCP_PUBLIC_PORT, default 8444),
published only on the Pi's loopback (docker-compose.yml), where only Tailscale's Funnel proxy reaches
it. It has *only* the discovery documents, client registration, the token exchange and /mcp: the
rest of the hub (the app, the API, the login, the approval page) doesn't exist on it, however
Funnel is configured. Plain HTTP on loopback; Funnel terminates TLS.

Runs only while MCP_PUBLIC_URL is set (the Funnel address). Unset = not on the internet.
"""
import asyncio
import contextlib
import logging
import os

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from connector.core import public_url
from connector.mcp_proxy import router as mcp_router
from connector.oauth import public_router

logger = logging.getLogger(__name__)


class _Server(uvicorn.Server):
    """Leaves signal handling to the main server, which stops this one in its shutdown."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


def build(main_state) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # Shares the main app's state (Redis via state.bus) but none of its routes.
    app.state.bus = main_state.bus
    app.state.connector_base = public_url()
    app.state.connector_public = True
    app.include_router(public_router)
    app.include_router(mcp_router)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(404)
    async def not_found(request: Request, exc):
        return JSONResponse({"detail": "Not found"}, status_code=404)

    return app


class PublicListener:
    def __init__(self, main_state):
        self.main_state = main_state
        self.server: _Server | None = None
        self.task: asyncio.Task | None = None

    async def start(self) -> None:
        if not public_url():
            logger.info("Claude connector: not on the internet (MCP_PUBLIC_URL unset)")
            return
        port = int(os.getenv("MCP_PUBLIC_PORT", "8444"))
        config = uvicorn.Config(build(self.main_state), host="0.0.0.0", port=port, lifespan="off",
                                # The access log shows paths only; none of these carry a secret.
                                log_level="info", access_log=True, proxy_headers=False,
                                server_header=False, limit_concurrency=50, timeout_keep_alive=10)
        self.server = _Server(config)
        self.task = asyncio.create_task(self.server.serve())
        logger.info("Claude connector: public listener on port %d", port)

    async def stop(self) -> None:
        if self.server is not None and self.task is not None:
            self.server.should_exit = True
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.task, 5)
