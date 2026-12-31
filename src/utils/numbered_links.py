"""Show a model the links of a text as numbers, so that it can't invent an address."""

from __future__ import annotations

import re
from typing import Any

_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_ADDRESS = re.compile(r"https?://[^\s<>()\"'\]]+")


def number_links(text: str) -> tuple[str, list[str]]:
    """The text with ``#1`` in place of the first address, and the addresses in that order."""
    addresses: dict[str, int] = {}

    def number(match: re.Match[str]) -> str:
        address = match[0].rstrip(".,;:")
        return f"#{addresses.setdefault(address, len(addresses) + 1)}{match[0][len(address) :]}"

    return _ADDRESS.sub(number, _IMAGE.sub("", text)), list(addresses)


def address_of(number: Any, addresses: list[str]) -> str | None:
    """The address behind a number a model named, or None if there is no such link."""
    try:
        position = int(str(number).lstrip("#"))
    except ValueError:
        return None
    return addresses[position - 1] if 0 < position <= len(addresses) else None
