"""Tests for serving the built web app from the API's origin."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

from src.api.middleware.security_headers import SecurityHeadersMiddleware
from src.api.middleware.web_app import API_PATHS, WebAppMiddleware

PAGE = {"Accept": "text/html,application/xhtml+xml"}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    site = tmp_path / "dist"
    (site / "assets").mkdir(parents=True)
    (site / "index.html").write_text("<title>ACA</title>")
    (site / "sw.js").write_text("// worker")
    (site / "assets" / "main-abc123.js").write_text("// app")
    (tmp_path / "secret.txt").write_text("secret")

    app = FastAPI()

    @app.get("/api/v1/digests/")
    async def digests() -> list[str]:
        return ["digest"]

    @app.middleware("http")
    async def require_login(request, call_next):
        if "x-admin-key" not in request.headers:
            return JSONResponse({"error": "login"}, status_code=401)
        return await call_next(request)

    app.add_middleware(WebAppMiddleware, directory=str(site))
    app.add_middleware(SecurityHeadersMiddleware, environment="production")
    return TestClient(app)


@pytest.mark.parametrize("path", ["/", "/login", "/review/digest/2"])
def test_pages_load_before_sign_in(client: TestClient, path: str) -> None:
    response = client.get(path, headers=PAGE)
    assert response.status_code == 200
    assert response.text == "<title>ACA</title>"
    assert response.headers["Cache-Control"] == "no-cache"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "microphone=(self)" in response.headers["Permissions-Policy"]


def test_only_hashed_assets_are_cached_forever(client: TestClient) -> None:
    asset = client.get("/assets/main-abc123.js")
    assert asset.text == "// app"
    assert "immutable" in asset.headers["Cache-Control"]
    assert client.get("/sw.js").headers["Cache-Control"] == "no-cache"


@pytest.mark.parametrize("path", ["/assets/old-999.js", "/..%2fsecret.txt", "/%2e%2e/secret.txt"])
def test_missing_and_outside_files_are_not_found(client: TestClient, path: str) -> None:
    response = client.get(path, headers=PAGE)
    assert response.status_code == 404
    assert "secret" not in response.text


@pytest.mark.parametrize("path", [*API_PATHS, "/api/v1/digests", "/shared/abc"])
def test_api_paths_still_require_a_login(client: TestClient, path: str) -> None:
    assert client.get(path, headers=PAGE).status_code == 401


def test_api_calls_keep_their_trailing_slash_redirect(client: TestClient) -> None:
    response = client.get("/api/v1/digests", headers={"X-Admin-Key": "key"})
    assert response.json() == ["digest"]
    assert "microphone=()" in response.headers["Permissions-Policy"]
    assert client.post("/login").status_code == 401


def test_the_service_worker_leaves_the_same_paths_alone() -> None:
    config = (Path(__file__).parents[2] / "web/vite.config.ts").read_text(encoding="utf-8")
    denied = re.search(r"/\^\\/\((?P<names>[^)]*)\)\(\\/\|\$\)/", config)
    assert denied
    names = {f"/{name}" for name in denied["names"].replace("\\", "").split("|")}
    assert names == set(API_PATHS)
