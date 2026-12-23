"""update.sh against a real git checkout, with the host's commands replaced."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/gx10/update.sh"
GIT = shutil.which("git") or "git"
DIGEST = "sha256:" + "ab" * 32
OTHER_LINES = "GX10_SQUID_DIGEST=" + "cd" * 32 + "\n"

# Unit state lives in files, so a test can make a unit busy or a backup fail.
SYSTEMCTL = """
echo "systemctl $*" >>"$FAKE/calls"
case "$1" in
  is-active) [[ -e "$FAKE/stack-up" ]] ;;
  stop) rm -f "$FAKE/stack-up" ;;
  start) [[ ! -e "$FAKE/backup-fails" ]] || exit 1
         [[ -e "$FAKE/no-offsite" ]] || echo new >"$FAKE/offsite-id" ;;
  show) case "$3 $5" in
      "InvocationID "*) cat "$FAKE/offsite-id" ;;
      "Result "*) if [[ -e "$FAKE/offsite-fails" ]]; then echo exit-code; else echo success; fi ;;
      "ActiveState "*) if [[ -e "$FAKE/busy-$5" ]]; then echo activating; else echo inactive; fi ;;
    esac ;;
esac
"""
PODMAN = """
echo "podman $*" >>"$FAKE/calls"
case "$*" in
  *"alembic current") echo "abc123 (head)" ;;
  *activate-ownership) echo "gx10 epoch 1: $(cat "$FAKE/ownership")" ;;
  *gx10-role-ready*) [[ ! -e "$FAKE/unready" ]] ;;
esac
"""
MAKE = """
echo "make ${*:3}" >>"$FAKE/calls"
sha="$(git -C "$GX10_ROOT_DIR" rev-parse --short HEAD)"
case "$3" in
  image) [[ ! -e "$FAKE/image-fails" ]] || exit 2
         echo "STEP 1/9"; echo "GX10_APP_IMAGE=ghcr.io/x/app:gx10-$sha@$DIGEST" ;;
  image-pins) sed -n 's/^GX10_APP_IMAGE=/app=/p' "$GX10_IMAGES_ENV" >"$GX10_RUNTIME_DIR/image-pins.ready" ;;
  start) touch "$FAKE/stack-up" ;;
esac
"""


class Host:
    def __init__(self, tmp: Path) -> None:
        self.fake = tmp / "fake"
        self.origin = tmp / "origin"
        self.checkout = tmp / "aca"
        self.images = tmp / "gx10-images.env"
        self.rollback = tmp / "rollback"
        run = tmp / "run"
        for directory in (self.fake, self.origin / "scripts/gx10", run):
            directory.mkdir(parents=True)
        for name, body in {
            "systemctl": SYSTEMCTL,
            "podman": PODMAN,
            "make": MAKE,
            "uv": 'echo "uv $*" >>"$FAKE/calls"',
        }.items():
            (self.fake / name).write_text(f"#!/usr/bin/env bash\nset -eu\n{body}\n")
            (self.fake / name).chmod(0o755)
        self.env = {
            "PATH": f"{self.fake}:{os.environ['PATH']}",
            "HOME": str(tmp),
            "FAKE": str(self.fake),
            "DIGEST": DIGEST,
            "GX10_ROOT_DIR": str(self.checkout),
            "GX10_IMAGES_ENV": str(self.images),
            "GX10_RUNTIME_DIR": str(run),
            "GX10_ROLLBACK_DIR": str(self.rollback),
            "GX10_POLL_SECONDS": "0",
            "GIT_CONFIG_GLOBAL": "/dev/null",
        }
        self.git(self.origin, "init", "-q", "-b", "main")
        shutil.copy2(SCRIPT, self.origin / "scripts/gx10/update.sh")
        self.old = self.release()
        subprocess.run([GIT, "clone", "-q", self.origin, self.checkout], check=True)
        (self.fake / "stack-up").touch()
        (self.fake / "offsite-id").write_text("yesterday\n")
        (self.fake / "ownership").write_text("active\n")
        self.old_pin = f"ghcr.io/x/app:gx10-{self.old[:8]}@{DIGEST}"
        self.images.write_text(f"GX10_APP_IMAGE={self.old_pin}\n{OTHER_LINES}")
        (run / "image-pins.ready").write_text(f"verified_at=1\napp={self.old_pin}\n")

    def git(self, where: Path, *args: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
        result = subprocess.run(
            [GIT, "-C", where, *identity, *args], check=True, capture_output=True, text=True
        )
        return result.stdout.strip()

    def release(self) -> str:
        self.git(self.origin, "add", "-A")
        self.git(self.origin, "commit", "-q", "--allow-empty", "-m", "release")
        return self.git(self.origin, "rev-parse", "HEAD")

    def run(self, half: str) -> subprocess.CompletedProcess[str]:
        # Always the checkout's own copy, as the Makefile does.
        script = self.checkout / "scripts/gx10/update.sh"
        return subprocess.run([script, half], env=self.env, capture_output=True, text=True)

    def calls(self) -> str:
        path = self.fake / "calls"
        return path.read_text() if path.exists() else ""

    def flag(self, name: str) -> Path:
        path = self.fake / name
        path.touch()
        return path


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def test_an_update_backs_up_pins_the_new_image_and_restarts(host: Host) -> None:
    new = host.release()

    prepared = host.run("prepare")

    assert prepared.returncode == 0, prepared.stderr
    assert "NOT applied" in prepared.stdout
    assert host.git(host.checkout, "rev-parse", "HEAD") == new
    pin, rest = host.images.read_text().split("\n", 1)
    assert pin.startswith(f"GX10_APP_IMAGE=ghcr.io/x/app:gx10-{new[:7]}")
    assert rest == OTHER_LINES
    assert host.images.stat().st_mode & 0o777 == 0o600
    assert (host.rollback / "revision").read_text().strip() == host.old
    assert host.old_pin in (host.rollback / "gx10-images.env").read_text()
    calls = host.calls()
    assert calls.index("start aca-gx10-backup") < calls.index("uv sync") < calls.index("make image")
    assert "systemctl stop" not in calls and "make start" not in calls

    applied = host.run("apply")

    assert applied.returncode == 0, applied.stdout + applied.stderr
    calls = host.calls()
    assert calls.index("stop aca-gx10") < calls.index("make image-pins") < calls.index("make start")
    assert "FAILED" not in applied.stdout


def test_the_build_half_runs_from_the_pulled_version(host: Host) -> None:
    script = host.origin / "scripts/gx10/update.sh"
    script.write_text("#!/usr/bin/env bash\necho pulled-version $1\n")
    host.release()

    assert "pulled-version build" in host.run("prepare").stdout


def test_a_failed_build_keeps_the_pin_and_a_retry_keeps_the_rollback_point(host: Host) -> None:
    host.release()
    before = host.images.read_text()
    failure = host.flag("image-fails")

    failed = host.run("prepare")

    assert failed.returncode != 0
    assert host.images.read_text() == before
    assert host.run("apply").returncode != 0
    assert (host.fake / "stack-up").exists()

    failure.unlink()
    retried = host.run("prepare")

    assert retried.returncode == 0, retried.stderr
    # The checkout has moved by now; the way back must still be the old version.
    assert (host.rollback / "revision").read_text().strip() == host.old
    assert host.calls().count("start aca-gx10-backup") == 1


@pytest.mark.parametrize("problem", ["backup-fails", "offsite-fails", "no-offsite"])
def test_nothing_is_pulled_without_a_good_backup(host: Host, problem: str) -> None:
    host.release()
    host.flag(problem)

    assert host.run("prepare").returncode != 0
    assert host.git(host.checkout, "rev-parse", "HEAD") == host.old
    assert "make image" not in host.calls()


def test_a_running_pipeline_blocks_both_halves(host: Host) -> None:
    host.release()
    busy = host.flag("busy-aca-gx10-daily-pipeline.service")
    assert "aca-gx10-daily-pipeline is running" in host.run("prepare").stderr
    busy.unlink()
    assert host.run("prepare").returncode == 0
    busy.touch()

    assert host.run("apply").returncode != 0
    assert "systemctl stop" not in host.calls()


def test_an_unhealthy_or_modified_host_is_refused(host: Host) -> None:
    host.release()
    (host.fake / "stack-up").unlink()
    assert "stack is not running" in host.run("prepare").stderr
    host.flag("stack-up")
    (host.checkout / "stray").touch()
    assert "local changes" in host.run("prepare").stderr
    (host.checkout / "stray").unlink()
    host.git(host.checkout, "switch", "-q", "--detach")
    assert "not on main" in host.run("prepare").stderr
    assert not host.rollback.exists()


def test_an_unknown_running_version_is_not_recorded_as_the_way_back(host: Host) -> None:
    host.release()
    host.git(host.checkout, "pull", "-q", "--ff-only")

    assert "record one by hand" in host.run("prepare").stderr


def test_nothing_happens_when_already_current(host: Host) -> None:
    result = host.run("prepare")

    assert result.returncode == 0 and "Already running" in result.stdout
    assert "systemctl start" not in host.calls()


@pytest.mark.parametrize("problem", ["unready", "ownership"])
def test_a_failed_check_fails_the_update(host: Host, problem: str) -> None:
    host.release()
    assert host.run("prepare").returncode == 0
    if problem == "ownership":
        (host.fake / "ownership").write_text("missing\n")
    else:
        host.flag(problem)

    result = host.run("apply")

    assert result.returncode != 0
    assert "FAILED" in result.stdout and "Rollback" in result.stderr
