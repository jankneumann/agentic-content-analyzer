"""Clients that must reach the internet through the gx-10's egress proxy.

App containers there have no direct route out. A library that ignores the proxy
variables fails only in production, so each test uses an unresolvable host: the
call can succeed only by going through the proxy.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httplib2
import pytest

ARTICLE = (
    "<html><head><meta charset='iso-8859-1'></head><body><article><h1>Caf\u00e9 report</h1>"
    + "<p>The caf\u00e9 published a long and detailed report about proxies today.</p>" * 8
    + "</article></body></html>"
).encode("iso-8859-1")


class _Proxy(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        # A proxied plain-HTTP request carries the absolute URL.
        status = 404 if self.path.endswith("/missing") else 200
        self._reply(status, ARTICLE)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self._reply(200, b"audio")

    def _reply(self, status: int, body: bytes) -> None:
        self.server.seen.append(self.path)  # type: ignore[attr-defined]
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        pass


@pytest.fixture
def proxy_requests(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Proxy)
    server.seen = []  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("http_proxy", "https_proxy", "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{server.server_port}")
    yield server.seen  # type: ignore[attr-defined]
    server.shutdown()
    server.server_close()


def test_google_client_transport_honours_the_proxy_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without PySocks httplib2 ignores the proxy silently and connects directly."""
    for name in ("https_proxy", "no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://user:secret@squid:3128")

    proxy = httplib2.proxy_info_from_environment("https")

    assert proxy is not None and proxy.isgood()
    assert (proxy.proxy_host, proxy.proxy_port) == ("squid", 3128)


def test_article_fetch_uses_the_proxy_and_detects_the_encoding(proxy_requests: list[str]) -> None:
    from src.parsers.html_markdown import convert_html_to_markdown

    markdown = convert_html_to_markdown(url="http://article.invalid/post")

    assert proxy_requests == ["http://article.invalid/post"]
    assert "The caf\u00e9 published" in markdown


def test_article_fetch_returns_nothing_for_an_unusable_response(
    proxy_requests: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.parsers import html_markdown

    assert html_markdown._fetch_html("http://article.invalid/missing") is None
    assert html_markdown._fetch_html("not a url") is None
    monkeypatch.setattr(html_markdown, "_FETCH_MAX_BYTES", 10)
    assert html_markdown._fetch_html("http://article.invalid/post") is None


@pytest.mark.asyncio
async def test_elevenlabs_uses_the_proxy(proxy_requests: list[str]) -> None:
    from src.delivery.tts_service import ElevenLabsTTSProvider

    provider = ElevenLabsTTSProvider(api_key="fixture")
    provider.base_url = "http://tts.invalid/v1"

    assert await provider.synthesize("hello", "voice") == b"audio"
    chunks = [chunk async for chunk in provider.synthesize_stream("hello", "voice")]

    assert b"".join(chunks) == b"audio"
    assert proxy_requests == [
        "http://tts.invalid/v1/text-to-speech/voice",
        "http://tts.invalid/v1/text-to-speech/voice/stream",
    ]
