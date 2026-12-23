"""Copying a store must freeze it, and must always thaw it again.

Stopping the container was the original design and it cannot work: these
services carry `restart: on-failure:5`, and Podman brought ClickHouse back up
0.45 seconds after the stop, so tar ran against a live store and exited with
"file changed as we read it". MinIO failed inside Podman's own namespace
teardown while the stop and the restart raced.

`podman pause` emits no "died" event, so no restart policy fires and nothing
races the copy. What it must never do is leave a store frozen.
"""

from __future__ import annotations

import os
import signal
import subprocess
import tarfile
from io import BytesIO
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
COMPONENT = ROOT / "scripts/gx10/backup/component.sh"


def _fixture(tmp_path: Path, *, pause_exit: int = 0, unpause_exit: int = 0) -> dict[str, str]:
    log = tmp_path / "calls.log"
    compose = tmp_path / "podman-compose.sh"
    compose.write_text(f'#!/usr/bin/env bash\necho "compose $*" >> "{log}"\nexit 0\n')
    podman = tmp_path / "podman"
    podman.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "podman $*" >> "{log}"\n'
        f'[[ "$1" == pause ]] && exit {pause_exit}\n'
        f'[[ "$1" == unpause ]] && exit {unpause_exit}\n'
        "exit 0\n"
    )
    compose.chmod(0o700)
    podman.chmod(0o700)

    persist = tmp_path / "srv"
    (persist / "clickhouse").mkdir(parents=True)
    (persist / "clickhouse" / "data.bin").write_bytes(b"cold copy")
    return {
        "PATH": os.environ["PATH"],
        "GX10_COMPOSE_BIN": str(compose),
        "GX10_PODMAN_BIN": str(podman),
        "GX10_PERSIST_ROOT": str(persist),
    }


def _calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def test_the_store_is_frozen_copied_and_thawed(tmp_path: Path) -> None:
    env = _fixture(tmp_path)

    result = subprocess.run([COMPONENT, "produce", "clickhouse"], env=env, capture_output=True)

    assert result.returncode == 0, result.stderr.decode()
    calls = _calls(tmp_path)
    assert calls == [
        "podman pause aca-gx10_clickhouse_1",
        "podman unpause aca-gx10_clickhouse_1",
    ], calls
    # Stopping hands the restart policy a "died" event to react to, which is
    # what put a live store under the copy.
    assert not any("stop" in call for call in calls)

    with tarfile.open(fileobj=BytesIO(result.stdout)) as archive:
        assert "./data.bin" in archive.getnames()


def test_a_refused_freeze_aborts_before_the_copy(tmp_path: Path) -> None:
    """A tar of a running store restores torn while looking like a backup."""
    env = _fixture(tmp_path, pause_exit=2)

    result = subprocess.run([COMPONENT, "produce", "clickhouse"], env=env, capture_output=True)

    assert result.returncode == 2
    assert result.stdout == b"", "no artifact may be produced from a live store"
    assert not any("unpause" in call for call in _calls(tmp_path))


def test_a_store_that_will_not_thaw_fails_the_component(tmp_path: Path) -> None:
    """The copy succeeded, but a store left frozen is an outage, not a backup."""
    env = _fixture(tmp_path, unpause_exit=1)

    result = subprocess.run([COMPONENT, "produce", "clickhouse"], env=env, capture_output=True)

    assert result.returncode == 1
    assert "podman unpause aca-gx10_clickhouse_1" in _calls(tmp_path)


@pytest.mark.parametrize("service", ["falkordb", "clickhouse", "minio"])
def test_every_offline_store_uses_the_same_sequence(service: str) -> None:
    source = COMPONENT.read_text(encoding="utf-8")
    assert f"{service}) paused_tar {service}" in source


def test_an_interrupted_copy_still_thaws_the_store(tmp_path: Path) -> None:
    """A run stopped mid-copy left ClickHouse frozen for nine days."""
    env = _fixture(tmp_path)
    # Larger than a pipe buffer, and nobody reads: tar blocks mid-copy.
    (tmp_path / "srv/clickhouse/big.bin").write_bytes(b"x" * 4_000_000)
    process = subprocess.Popen(
        [COMPONENT, "produce", "clickhouse"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert process.stdout is not None
        process.stdout.read(1)  # the copy has started
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=20) == 143
    finally:
        process.kill()
        process.wait()
    assert _calls(tmp_path)[-1] == "podman unpause aca-gx10_clickhouse_1"


def test_a_failed_stream_lets_the_producer_thaw(tmp_path: Path, monkeypatch) -> None:
    """The quota or a full disk ends the stream from the reading side."""
    from scripts.gx10.backup import runtime

    env = _fixture(tmp_path)
    # Several chunks, so the copy is still running when the first is refused.
    (tmp_path / "srv/clickhouse/big.bin").write_bytes(b"x" * runtime._STREAM_CHUNK * 8)
    age = tmp_path / "age"
    age.write_text("#!/bin/sh\nprintf 'age-encryption.org/v1\\n'\nexec cat\n")
    age.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{env['PATH']}")
    monkeypatch.setattr(
        runtime, "component_environment", lambda: env | {"PATH": f"{tmp_path}:{env['PATH']}"}
    )

    with pytest.raises(runtime.ComponentQuotaExceededError):
        runtime.stream_component(
            [str(COMPONENT), "produce", "clickhouse"],
            recipient="age1test",
            destination=tmp_path / "clickhouse-20261214T030000Z.age",
            limit_bytes=1000,
        )

    assert _calls(tmp_path)[-1] == "podman unpause aca-gx10_clickhouse_1"
    assert not list(tmp_path.glob(".*.partial"))


@pytest.mark.parametrize(("state", "thawed"), [("paused", 3), ("running", 0)])
def test_thaw_only_touches_frozen_stores(tmp_path: Path, state: str, thawed: int) -> None:
    env = _fixture(tmp_path)
    podman = Path(env["GX10_PODMAN_BIN"])
    fake = podman.read_text().removesuffix("exit 0\n")
    podman.write_text(f'{fake}[[ "$1" == container ]] && echo {state}\nexit 0\n')

    result = subprocess.run([COMPONENT, "thaw"], env=env, capture_output=True, timeout=20)

    assert result.returncode == 0, result.stderr.decode()
    assert sum(" unpause " in call for call in _calls(tmp_path)) == thawed
