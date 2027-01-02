"""Exercise MCP registration against temporary project and user homes."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from scripts.configure_mcp import SERVER, configure

PROJECT = ["claude", "codex"]
DESKTOP = ["claude-desktop", "codex-desktop"]


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    root = tmp_path / 'checkout with "quotes"'
    program = root / ".venv/bin/aca-mcp"
    program.parent.mkdir(parents=True)
    program.touch(mode=0o700)
    (root / ".codex").mkdir()
    return root


@pytest.mark.parametrize("clients", [PROJECT, DESKTOP])
def test_round_trip(checkout: Path, tmp_path: Path, clients: list[str]) -> None:
    home = tmp_path / "home"
    if clients == PROJECT:
        claude = checkout / ".mcp.json"
        codex = checkout / ".codex/config.toml"
    else:
        claude = home / "Library/Application Support/Claude/claude_desktop_config.json"
        codex = home / ".codex/config.toml"
        claude.parent.mkdir(parents=True)
        codex.parent.mkdir()

    existing = {"preferences": {"theme": "dark"}, "mcpServers": {"other": {"command": "other"}}}
    initial = '# keep this comment\n[mcp_servers.other]\nargs = ["a", "b"]\n'
    claude.write_text(json.dumps(existing))
    codex.write_text(initial)
    configure(checkout, home, clients, install=True)
    installed = (claude.read_bytes(), codex.read_bytes())
    for path in [claude, codex]:
        assert path.stat().st_mode & 0o077 == 0
    for entry in [
        json.loads(claude.read_text())["mcpServers"][SERVER],
        tomllib.loads(codex.read_text())["mcp_servers"][SERVER],
    ]:
        assert Path(entry["command"]) == checkout / ".venv/bin/aca-mcp"
        assert entry["args"] == []
        assert entry["env"] == {"MCP_TRANSPORT": "stdio"}
    assert tomllib.loads(codex.read_text())["mcp_servers"][SERVER]["cwd"] == str(checkout)
    configure(checkout, home, clients, install=True)
    assert (claude.read_bytes(), codex.read_bytes()) == installed

    following = '[profile]\nvalues = [\n  "a", "b"\n]\n'
    with codex.open("a") as stream:
        stream.write(following)
    for _ in range(2):
        configure(checkout, home, clients, install=False)
        assert json.loads(claude.read_text()) == existing
        assert codex.read_text() == initial + following
    if clients == PROJECT:
        assert not home.exists()
    else:
        assert not (checkout / ".mcp.json").exists()


@pytest.mark.parametrize(
    "config",
    [
        "[invalid",
        "mcp_servers = 1",
        f'[mcp_servers."{SERVER}"]\ncommand = "custom"\n',
        f"[mcp_servers.{SERVER}]\nenabled = false\n",
    ],
)
def test_preflight_preserves_user_configuration(
    checkout: Path, tmp_path: Path, config: str
) -> None:
    codex = checkout / ".codex/config.toml"
    codex.write_text(config)
    for install in (True, False):
        with pytest.raises(ValueError, match="config.toml"):
            configure(checkout, tmp_path, PROJECT, install=install)
        assert not (checkout / ".mcp.json").exists()
        assert codex.read_text() == config


def test_fresh_install_and_uninstall_after_venv_removal(checkout: Path, tmp_path: Path) -> None:
    configure(checkout, tmp_path, PROJECT, install=True)
    (checkout / ".venv/bin/aca-mcp").unlink()
    configure(checkout, tmp_path, PROJECT, install=False)
    assert json.loads((checkout / ".mcp.json").read_text()) == {}
    assert tomllib.loads((checkout / ".codex/config.toml").read_text()) == {}
    with pytest.raises(ValueError, match="uv sync"):
        configure(checkout, tmp_path, PROJECT, install=True)


def test_rejects_linked_or_custom_json_config(checkout: Path, tmp_path: Path) -> None:
    config = checkout / ".mcp.json"
    other = tmp_path / "outside.json"
    other.write_text("{}")
    config.symlink_to(other)
    with pytest.raises(ValueError, match="linked"):
        configure(checkout, tmp_path, PROJECT, install=True)
    assert other.read_text() == "{}"
    config.unlink()
    custom = {"mcpServers": {SERVER: {"command": "custom"}}}
    config.write_text(json.dumps(custom))
    with pytest.raises(ValueError, match="different settings"):
        configure(checkout, tmp_path, PROJECT, install=False)
    assert json.loads(config.read_text()) == custom


def test_uninstall_original_desktop_entries(checkout: Path, tmp_path: Path) -> None:
    home = tmp_path / "home"
    claude = home / "Library/Application Support/Claude/claude_desktop_config.json"
    codex = home / ".codex/config.toml"
    claude.parent.mkdir(parents=True)
    codex.parent.mkdir()
    command = str(checkout / ".venv/bin/aca-mcp")
    legacy = {"command": command, "args": [], "cwd": str(checkout)}
    claude.write_text(json.dumps({"mcpServers": {SERVER: legacy}}))
    codex.write_text(
        f"[mcp_servers.{SERVER}]\ncommand = {json.dumps(command)}\n"
        f"args = []\ncwd = {json.dumps(str(checkout))}\n"
        '[mcp_servers.keep]\ncommand = "keep"\n'
    )
    configure(checkout, home, DESKTOP, install=False)
    assert json.loads(claude.read_text()) == {}
    assert codex.read_text() == '[mcp_servers.keep]\ncommand = "keep"\n'
