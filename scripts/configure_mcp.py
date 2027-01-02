"""Manage just this checkout's stdio server in the selected MCP clients."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import tomllib
from pathlib import Path
from typing import Any

SERVER = "newsletter-aggregator"


def update_json(text: str, entry: dict[str, Any], install: bool) -> str:
    config = json.loads(text) if text else {}
    if not isinstance(config, dict) or not isinstance(config.get("mcpServers", {}), dict):
        raise ValueError("expected a JSON object with an mcpServers object")
    servers = config.setdefault("mcpServers", {})
    if not install and servers.get(SERVER) == {k: v for k, v in entry.items() if k != "env"}:
        # The original desktop installer omitted the explicit stdio environment.
        entry = servers[SERVER]
    if SERVER in servers and servers[SERVER] != entry:
        raise ValueError(f"existing {SERVER} has different settings")
    if (SERVER in servers) == install:
        return text
    if install:
        servers[SERVER] = entry
    else:
        del servers[SERVER]
        if not servers:
            del config["mcpServers"]
    return json.dumps(config, indent=2) + "\n"


def update_toml(text: str, entry: dict[str, Any], install: bool) -> str:
    # Keep comments, formatting, and unrelated tables byte-for-byte. Only remove
    # an exact generated block, including the original desktop installer format.
    config = tomllib.loads(text)
    servers = config.setdefault("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("expected an mcp_servers table")
    legacy = {key: value for key, value in entry.items() if key != "env"}
    block = f"[mcp_servers.{SERVER}]\n" + "".join(
        f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in legacy.items()
    )
    if not install and servers.get(SERVER) == legacy:
        entry = legacy
    else:
        block += 'env = { MCP_TRANSPORT = "stdio" }\n'
    if SERVER in servers and servers[SERVER] != entry:
        raise ValueError(f"existing {SERVER} has different settings")
    if (SERVER in servers) == install:
        return text
    if install:
        servers[SERVER] = entry
        result = text + ("\n" if text and not text.endswith("\n") else "") + block
    else:
        if text.count(block) != 1:
            raise ValueError(f"custom {SERVER} table, remove it manually")
        del servers[SERVER]
        result = text.replace(block, "", 1)
        if not servers and "mcp_servers" not in tomllib.loads(result):
            del config["mcp_servers"]
    if tomllib.loads(result) != config:
        raise ValueError("would change unrelated TOML settings")
    return result


def configure(root: Path, home: Path, clients: list[str], *, install: bool) -> None:
    executable = root / ".venv/bin/aca-mcp"
    if install and not (executable.is_file() and os.access(executable, os.X_OK)):
        raise ValueError("missing .venv/bin/aca-mcp, run uv sync --frozen --extra dev")
    paths = {
        "claude": root / ".mcp.json",
        "codex": root / ".codex/config.toml",
        "claude-desktop": home / "Library/Application Support/Claude/claude_desktop_config.json",
        "codex-desktop": home / ".codex/config.toml",
    }
    changes = {}
    for client in clients:
        path = paths[client]
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError(f"refusing to replace linked config at {path}")
        if client.endswith("-desktop") and install and not path.parent.is_dir():
            raise ValueError(f"no client configuration directory at {path.parent}")
        entry: dict[str, Any] = {"command": str(executable), "args": []}
        if client != "claude":
            entry["cwd"] = str(root)
        entry["env"] = {"MCP_TRANSPORT": "stdio"}
        update = update_toml if path.suffix == ".toml" else update_json
        original = path.read_bytes().decode() if path.exists() else ""
        try:
            result = update(original, entry, install)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        if result != original:
            changes[path] = result

    # Check all requested clients before the first write. Use private temp files
    # on the same filesystem so each replacement is atomic.
    for path, result in changes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp.write(result.encode())
        try:
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)
        print(f"Updated {path}")
    if not changes:
        print("No MCP configuration changes needed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "uninstall"])
    parser.add_argument(
        "clients", nargs="+", choices=["claude", "codex", "claude-desktop", "codex-desktop"]
    )
    args = parser.parse_args()
    try:
        configure(Path.cwd(), Path.home(), args.clients, install=args.action == "install")
    except (OSError, ValueError) as error:
        parser.error(str(error))
