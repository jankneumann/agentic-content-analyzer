"""The CLI reaches an API behind an authenticating TLS proxy (the gx-10's Caddy)."""

from __future__ import annotations

import base64
import datetime as dt
import ipaddress
import json
import ssl
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
from pydantic import ValidationError

from src.clients.api_connection import ApiConnectionConfigError, api_connection_options
from src.config.settings import Settings

USERNAME = "operator"
PASSWORD = "caddy-login-for-tests"
ADMIN_KEY = "admin-key-for-tests"


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


def _basic(username: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()


# ── Settings ─────────────────────────────────────────────────────────────


def test_blank_options_mean_unset() -> None:
    settings = _settings(api_basic_auth_username="", api_basic_auth_password="", api_ca_bundle=" ")

    assert settings.api_basic_auth_username is None
    assert settings.api_basic_auth_password is None
    assert settings.api_ca_bundle is None
    assert api_connection_options(settings) == {}


@pytest.mark.parametrize(
    "overrides",
    [{"api_basic_auth_username": USERNAME}, {"api_basic_auth_password": PASSWORD}],
)
def test_half_a_basic_auth_pair_is_rejected(overrides: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="must be set together"):
        _settings(**overrides)


# ── Option building ──────────────────────────────────────────────────────


def test_basic_auth_becomes_an_authorization_header() -> None:
    settings = _settings(
        api_base_url="https://gx10.home.arpa",
        api_basic_auth_username=USERNAME,
        api_basic_auth_password=PASSWORD,
    )

    auth = api_connection_options(settings)["auth"]
    request = next(auth.auth_flow(httpx.Request("GET", "https://gx10.home.arpa/health")))

    assert request.headers["Authorization"] == _basic(USERNAME, PASSWORD)


def test_basic_auth_is_refused_over_plain_http_to_a_remote_host() -> None:
    settings = _settings(
        api_base_url="http://gx10.home.arpa",
        api_basic_auth_username=USERNAME,
        api_basic_auth_password=PASSWORD,
    )

    with pytest.raises(ApiConnectionConfigError, match="refusing to send basic-auth"):
        api_connection_options(settings)


def test_basic_auth_over_plain_http_is_allowed_on_loopback() -> None:
    settings = _settings(
        api_base_url="http://127.0.0.1:8000",
        api_basic_auth_username=USERNAME,
        api_basic_auth_password=PASSWORD,
    )

    assert "auth" in api_connection_options(settings)


def test_a_missing_ca_bundle_names_the_path(tmp_path: Path) -> None:
    missing = tmp_path / "gx10-caddy-root.crt"

    with pytest.raises(ApiConnectionConfigError, match=str(missing)):
        api_connection_options(_settings(api_ca_bundle=str(missing)))


def test_a_ca_bundle_that_is_not_pem_is_rejected(tmp_path: Path) -> None:
    bundle = tmp_path / "not-a-cert.crt"
    bundle.write_text("not a certificate\n")

    with pytest.raises(ApiConnectionConfigError, match="not a PEM certificate bundle"):
        api_connection_options(_settings(api_ca_bundle=str(bundle)))


def test_partial_settings_stand_ins_get_no_options() -> None:
    """CLI tests pass MagicMock settings; mock attributes are not configuration."""

    assert api_connection_options(MagicMock(api_base_url="https://example.test")) == {}


# ── End to end over real TLS ─────────────────────────────────────────────


def _issue_ca(name: str) -> tuple[Any, Any]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    return key, cert


def _issue_leaf(ca_key: Any, ca_cert: Any) -> tuple[Any, Any]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    return key, cert


def _write_pem(path: Path, *, cert: Any, key: Any = None) -> Path:
    from cryptography.hazmat.primitives import serialization

    data = cert.public_bytes(serialization.Encoding.PEM)
    if key is not None:
        data += key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    path.write_bytes(data)
    return path


class _ProxyStandIn(BaseHTTPRequestHandler):
    """Answers like Caddy in front of the API: basic auth first, then the route."""

    seen: list[dict[str, str | None]]

    def do_GET(self) -> None:
        self.seen.append(
            {
                "authorization": self.headers.get("Authorization"),
                "admin_key": self.headers.get("X-Admin-Key"),
            }
        )
        if self.headers.get("Authorization") != _basic(USERNAME, PASSWORD):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="restricted"')
            self.end_headers()
            return
        body = json.dumps({"status": "ok"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        pass


@pytest.fixture
def tls_proxy(tmp_path: Path) -> Iterator[dict[str, Any]]:
    pytest.importorskip("cryptography")
    ca_key, ca_cert = _issue_ca("test proxy root CA")
    leaf_key, leaf_cert = _issue_leaf(ca_key, ca_cert)
    _, other_ca = _issue_ca("unrelated root CA")

    server_pem = _write_pem(tmp_path / "server.pem", cert=leaf_cert, key=leaf_key)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(server_pem)

    handler = type("Handler", (_ProxyStandIn,), {"seen": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {
            "url": f"https://127.0.0.1:{server.server_address[1]}",
            "ca_bundle": str(_write_pem(tmp_path / "root.crt", cert=ca_cert)),
            "other_ca_bundle": str(_write_pem(tmp_path / "other-root.crt", cert=other_ca)),
            "seen": handler.seen,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _proxy_settings(proxy: dict[str, Any], **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "api_base_url": proxy["url"],
        "admin_api_key": ADMIN_KEY,
        "api_basic_auth_username": USERNAME,
        "api_basic_auth_password": PASSWORD,
        "api_ca_bundle": proxy["ca_bundle"],
    }
    values.update(overrides)
    return _settings(**values)


def test_cli_api_client_passes_the_proxy_with_both_credentials(
    tls_proxy: dict[str, Any],
) -> None:
    from src.cli.api_client import get_api_client

    with patch("src.config.settings.get_settings", return_value=_proxy_settings(tls_proxy)):
        client = get_api_client()
    try:
        assert client.health_check() is True
    finally:
        client.close()

    assert tls_proxy["seen"] == [
        {"authorization": _basic(USERNAME, PASSWORD), "admin_key": ADMIN_KEY}
    ]


def test_workflow_client_factory_passes_the_proxy(tls_proxy: dict[str, Any]) -> None:
    from src.cli.workflow_commands import default_client_factory

    with patch("src.config.settings.get_settings", return_value=_proxy_settings(tls_proxy)):
        client = default_client_factory()
    with client:
        response = client._client.get("/health")

    assert response.status_code == 200
    assert tls_proxy["seen"][0]["authorization"] == _basic(USERNAME, PASSWORD)


def test_without_the_ca_bundle_the_proxy_certificate_is_rejected(
    tls_proxy: dict[str, Any],
) -> None:
    options = api_connection_options(_proxy_settings(tls_proxy, api_ca_bundle=None))

    with httpx.Client(base_url=tls_proxy["url"], **options) as client:
        with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
            client.get("/health")

    assert tls_proxy["seen"] == []


def test_a_bundle_from_another_ca_does_not_trust_the_proxy(tls_proxy: dict[str, Any]) -> None:
    settings = _proxy_settings(tls_proxy, api_ca_bundle=tls_proxy["other_ca_bundle"])

    with httpx.Client(base_url=tls_proxy["url"], **api_connection_options(settings)) as client:
        with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
            client.get("/health")


def test_a_wrong_proxy_password_is_refused_by_the_proxy(tls_proxy: dict[str, Any]) -> None:
    settings = _proxy_settings(tls_proxy, api_basic_auth_password="wrong-password")

    with httpx.Client(base_url=tls_proxy["url"], **api_connection_options(settings)) as client:
        assert client.get("/health").status_code == 401
