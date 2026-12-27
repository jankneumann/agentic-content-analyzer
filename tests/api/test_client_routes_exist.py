"""Every address the web app, CLI and MCP tools call must exist in the API.

A call to a missing address fails at run time only, often without a visible
message, so a button or command seems to do nothing.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest

from src.api.app import app

ROOT = Path(__file__).resolve().parents[2]
SOURCES = {
    "web": (ROOT / "web/src", "*.ts*"),
    "cli": (ROOT / "src/cli", "*.py"),
    "mcp": (ROOT / "src/mcp_tools", "*.py"),
    "clients": (ROOT / "src/clients", "*.py"),
}
# client.get<T>("/x"), request_json("GET", f"/x/{id}"), fetch(`${BASE}/x`, { method: "POST" })
CALL = re.compile(
    r"""\.\s*(get|post|put|patch|delete)\s*(?:<[^;(]*?>)?\(\s*f?(["'`])(/[^"'`]*)\2""", re.S
)
CALL_WITH_METHOD = re.compile(
    r"""\(\s*["'](GET|POST|PUT|PATCH|DELETE)["']\s*,\s*f?(["'`])(/[^"'`]*)\2"""
)
FETCH = re.compile(
    r"""fetch\(\s*`\$\{\w+\}(/[^`]*)`(?:\s*,\s*\{[^}]*?method:\s*["'](\w+)["'])?""", re.S
)
COMMENT = re.compile(r"/\*.*?\*/|^\s*//[^\n]*|^\s*#[^\n]*", re.S | re.M)


def calls(source: str) -> list[tuple[str, str]]:
    source = COMMENT.sub("", source)
    found = [(m[1].upper(), m[3]) for m in CALL.finditer(source)]
    found += [(m[1], m[3]) for m in CALL_WITH_METHOD.finditer(source)]
    found += [((m[2] or "GET").upper(), m[1]) for m in FETCH.finditer(source)]
    return found


# The variable part is one of these, chosen in the code.
CHOICES = {"/api/v1/contents/{content_id}/{suffix}": ("references", "cited-by")}


def missing(method: str, address: str) -> bool:
    if address in CHOICES:
        base = address.rsplit("/", 1)[0]
        return any(missing(method, f"{base}/{choice}") for choice in CHOICES[address])
    path = re.sub(r"\$?\{[^{}]*\}", "X", address).split("?")[0]
    # "/items${query}" is "/items" with an optional query string.
    paths = {path, re.sub(r"(?<=[^/])X$", "", path)}
    paths |= {f"/api/v1{p}" for p in paths}
    for route, operations in app.openapi()["paths"].items():
        pattern = re.sub(r"\\\{.*?\\\}", "[^/]+", re.escape(route))
        if method.lower() in operations and any(re.fullmatch(pattern, p) for p in paths):
            return False
    return True


@pytest.mark.parametrize("client", SOURCES)
def test_every_called_address_exists(client):
    folder, pattern = SOURCES[client]
    problems, checked = [], 0
    for file in sorted(folder.rglob(pattern)):
        if "__tests__" in file.parts or ".test." in file.name:
            continue
        for method, address in calls(file.read_text(encoding="utf-8")):
            checked += 1
            if missing(method, address):
                problems.append(f"{file.relative_to(ROOT)}: {method} {address}")
    assert not problems, "\n".join(problems)
    assert checked or client == "clients", "no calls found; the patterns no longer match"


def test_a_missing_address_and_a_wrong_method_are_found():
    source = """
    fetch(`${API_BASE_URL}/contents/summarize/status/${id}`, { headers: {} })
    apiClient.delete<void>(`/digests/${id}/sections`)
    apiClient.get<Digest>(`/digests/${id}`)
    """
    assert [address for method, address in calls(source) if missing(method, address)] == [
        "/digests/${id}/sections",
        "/contents/summarize/status/${id}",
    ]


SORTED_PAGES = {
    "contents": "content_routes.CONTENT_SORT_FIELDS",
    "summaries": "summary_routes.SUMMARY_SORT_FIELDS",
    "digests": "digest_routes.DIGEST_SORT_FIELDS",
    "scripts": "script_routes.SCRIPT_SORT_FIELDS",
    "podcasts": "podcast_routes.PODCAST_SORT_FIELDS",
    "audio-digests": "audio_digest_routes.AUDIO_DIGEST_SORT_FIELDS",
}


@pytest.mark.parametrize("page", SORTED_PAGES)
def test_every_sortable_column_sorts(page):
    """The API falls back to the date for unknown fields, so a click would do nothing."""
    module, name = SORTED_PAGES[page].split(".")
    accepted = getattr(importlib.import_module(f"src.api.{module}"), name)
    source = (ROOT / f"web/src/routes/{page}.tsx").read_text(encoding="utf-8")
    columns = set(re.findall(r'column="(\w+)"', source))
    assert columns, "no sortable columns found; the pattern no longer matches"
    assert columns <= set(accepted)
