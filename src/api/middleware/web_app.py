"""Serves the built web app from the API's own origin."""

from __future__ import annotations

from pathlib import PurePosixPath

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, PlainTextResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

# Paths the API (or Caddy, for /langfuse) answers itself. Everything else is a page.
API_PATHS = (
    "/api",
    "/health",
    "/ready",
    "/shared",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/langfuse",
)


class WebAppMiddleware:
    """Answer page and asset requests from ``directory``; pass the rest on.

    A middleware rather than a catch-all route: such a route would match first
    and disable the router's trailing-slash redirects, which API clients use.
    It runs outside AuthMiddleware because the login page must load before
    anyone is signed in. The files hold no data; every API call still needs
    a session or key.
    """

    def __init__(self, app: ASGIApp, directory: str) -> None:
        self.app = app
        self.files = StaticFiles(directory=directory)
        self.index = f"{directory}/index.html"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._is_page_request(scope):
            await self.app(scope, receive, send)
            return
        response = await self._respond(scope)
        await response(scope, receive, send)

    @staticmethod
    def _is_page_request(scope: Scope) -> bool:
        path = scope["path"]
        return scope["method"] in {"GET", "HEAD"} and not any(
            path == prefix or path.startswith(f"{prefix}/") for prefix in API_PATHS
        )

    async def _respond(self, scope: Scope) -> Response:
        path = PurePosixPath(scope["path"].lstrip("/"))
        # Vite puts a content hash in every name under assets/; no other file has one.
        immutable = path.parts[:1] == ("assets",)
        headers = {
            # Voice input needs the microphone, which API responses deny.
            "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
            "Cache-Control": "public, max-age=31536000, immutable" if immutable else "no-cache",
        }
        try:
            response = await self.files.get_response(str(path), scope)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            # A missing file must not come back as HTML with a 200.
            if path.suffix or "text/html" not in Headers(scope=scope).get("accept", ""):
                return PlainTextResponse("Not found", status_code=404)
            # The browser router owns this path.
            response = FileResponse(self.index)
        response.headers.update(headers)
        return response
