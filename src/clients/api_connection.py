"""httpx options for reaching the ACA API through an authenticating TLS proxy.

The gx-10 serves the API only through Caddy, which demands HTTP basic auth and
presents a certificate from its own internal CA (`tls internal`). The API itself
authenticates with ``X-Admin-Key``; the basic-auth pair only gets a request past
the proxy, and the API never reads the ``Authorization`` header.
"""

from __future__ import annotations

import ipaddress
import ssl
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx
from pydantic import SecretStr

if TYPE_CHECKING:
    from src.config.settings import Settings


class ApiConnectionConfigError(ValueError):
    """The API connection options cannot be used as configured."""


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def api_connection_options(settings: Settings) -> dict[str, Any]:
    """Return the ``auth`` and ``verify`` keyword arguments for an API client.

    Both keys are absent when nothing is configured, so callers keep httpx's
    defaults (no auth, the system trust store).
    """
    options: dict[str, Any] = {}
    # Read by type, not presence: callers and tests also pass partial settings stand-ins.
    username = getattr(settings, "api_basic_auth_username", None)
    password = getattr(settings, "api_basic_auth_password", None)
    ca_bundle = getattr(settings, "api_ca_bundle", None)

    if isinstance(username, str) and isinstance(password, SecretStr):
        url = urlparse(settings.api_base_url)
        if url.scheme != "https" and not _is_loopback(url.hostname or ""):
            raise ApiConnectionConfigError(
                f"refusing to send basic-auth credentials over {url.scheme or 'plain'}:// "
                f"to {url.hostname}; use an https:// api_base_url"
            )
        options["auth"] = httpx.BasicAuth(username, password.get_secret_value())

    if isinstance(ca_bundle, str):
        bundle = Path(ca_bundle).expanduser()
        if not bundle.is_file():
            raise ApiConnectionConfigError(
                f"api_ca_bundle {bundle} is not a file; copy the proxy's root CA there"
            )
        try:
            # cafile only: the bundle replaces the system store rather than adding to it.
            options["verify"] = ssl.create_default_context(cafile=str(bundle))
        except ssl.SSLError as exc:
            raise ApiConnectionConfigError(
                f"api_ca_bundle {bundle} is not a PEM certificate bundle: {exc}"
            ) from exc

    return options
