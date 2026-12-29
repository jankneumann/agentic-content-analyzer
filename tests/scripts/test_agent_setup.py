"""Checks for the shared skill catalog and ACA-specific workflow behavior."""

from __future__ import annotations

import json
import runpy
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / ".agents/skills"


def test_shared_skill_catalog() -> None:
    manifest = json.loads((SKILLS / "install-manifest.json").read_text())
    catalog = set(manifest["skills"])
    assert catalog == {p.parent.name for p in SKILLS.glob("*/SKILL.md")}
    for name in catalog:
        skill = SKILLS / name / "SKILL.md"
        text = skill.read_text()
        header = yaml.safe_load(text.split("---", 2)[1])
        for old_root in (".codex/skills", ".gemini/skills"):
            assert old_root not in text, name
        assert header["name"] == name
        assert header["description"].strip(), name
        assert (ROOT / ".claude/skills" / name / "SKILL.md").samefile(skill)
    for name, dependencies in manifest["cross_skill_dependencies"].items():
        assert name in catalog
        assert set(dependencies) <= catalog | set(manifest["shared_libraries"])
    for entry in manifest["smoke_entrypoints"]:
        assert (SKILLS / entry["path"]).is_file()


def test_openspec_commands_and_assets() -> None:
    claude = ROOT / ".claude/commands/opsx"
    gemini = ROOT / ".gemini/commands/opsx"
    commands = {p.stem for p in claude.glob("*.md")}
    assert commands == {p.stem for p in gemini.glob("*.toml")}
    workflows = {p.parent.name for p in SKILLS.glob("openspec-*/SKILL.md")}
    aliases = {
        "sync": "sync-specs",
        "explore": "explore",
        "onboard": "onboard",
        "propose": "propose",
    }
    assert workflows == {f"openspec-{aliases.get(cmd, cmd + '-change')}" for cmd in commands}
    for name in commands:
        assert tomllib.loads((gemini / f"{name}.toml").read_text())["prompt"]
    for assets in SKILLS.glob("*/install_assets/openspec"):
        for path in assets.rglob("*"):
            if path.is_file():
                installed = ROOT / "openspec" / path.relative_to(assets)
                assert installed.read_bytes() == path.read_bytes(), installed


def test_merge_defaults_preserve_commit_history(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts = SKILLS / "merge-pull-requests/scripts"
    monkeypatch.syspath_prepend(str(scripts))
    resolve = runpy.run_path(str(scripts / "merge_pr.py"))["resolve_strategy"]
    for origin in ("openspec", "codex", "dependabot", "renovate", "sentinel", "other", None):
        assert resolve(None, origin) == "rebase"
        assert resolve("squash", origin) == "squash"
        assert resolve("merge", origin) == "merge"
