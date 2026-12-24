"""The gx-10 embedding server: isolated, verified, and nothing depends on it."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/gx10/fetch_embedding_model.sh"
COMPOSE = yaml.safe_load((ROOT / "docker-compose.gx10.yml").read_text())["services"]


def test_the_server_is_isolated_and_optional() -> None:
    service = COMPOSE["embeddings"]
    assert service["networks"] == ["application"]
    assert service["read_only"] is True
    assert all(volume.endswith(":ro") for volume in service["volumes"])
    for name, other in COMPOSE.items():
        assert "embeddings" not in (other.get("depends_on") or {}), name


def test_the_profile_names_the_model_the_server_serves() -> None:
    search = yaml.safe_load((ROOT / "profiles/gx10.yaml").read_text())["settings"]["search"]
    command = COMPOSE["embeddings"]["command"]
    port = command[command.index("--port") + 1]

    assert search["embedding_provider"] == "server"
    assert search["embedding_base_url"] == f"http://embeddings:{port}"
    assert search["embedding_model"] == command[command.index("--served-model-name") + 1]
    mounted = COMPOSE["embeddings"]["volumes"][0].split(":")[0]
    assert mounted in SCRIPT.read_text()


@pytest.fixture
def fetch(tmp_path: Path):
    """The real script against a local copy whose checksums it is given."""
    source = tmp_path / "source"
    text = SCRIPT.read_text()
    for digest, name in re.findall(r"^([0-9a-f]{64})  ([^\s\"]+)", text, re.MULTILINE):
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(name)
        text = text.replace(digest, hashlib.sha256(name.encode()).hexdigest())
    script = tmp_path / "fetch.sh"
    script.write_text(text)
    podman = tmp_path / "podman"
    podman.write_text(
        f'#!/usr/bin/env bash\necho "$*" >>"{tmp_path}/podman.log"\n[[ $1 == pull ]]\n'
    )
    podman.chmod(0o755)

    def run() -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": os.environ["PATH"],
            "GX10_ROOT_DIR": str(ROOT),
            "GX10_EMBEDDING_MODEL_DIR": str(tmp_path / "models/bge"),
            "GX10_EMBEDDING_MODEL_URL": source.as_uri(),
            "GX10_PODMAN_BIN": str(podman),
        }
        return subprocess.run(["/bin/bash", script], env=env, capture_output=True, text=True)

    return run, source, tmp_path


def test_the_model_is_downloaded_once(fetch) -> None:
    run, source, tmp = fetch

    first = run()

    assert first.returncode == 0, first.stderr
    model = tmp / "models/bge"
    assert (model / "onnx/model.onnx").read_text() == "onnx/model.onnx"
    assert model.stat().st_mode & 0o005 == 0o005
    assert "pull ghcr.io/huggingface/" in (tmp / "podman.log").read_text()

    source.rename(tmp / "offline")
    assert run().returncode == 0


def test_a_tampered_download_is_refused(fetch) -> None:
    run, source, tmp = fetch
    (source / "config.json").write_text("something else")

    assert run().returncode != 0
    assert list((tmp / "models").iterdir()) == []


def test_a_damaged_copy_is_replaced(fetch) -> None:
    run, _source, tmp = fetch
    run()
    (tmp / "models/bge/config.json").write_text("damaged")

    assert run().returncode == 0
    assert (tmp / "models/bge/config.json").read_text() == "config.json"
