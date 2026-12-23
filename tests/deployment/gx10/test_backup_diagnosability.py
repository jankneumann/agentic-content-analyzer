"""A failed component must say why, and the units must be able to run Podman.

The first real backup produced six components: one succeeded and five reported
`component_backup_failed` with no reason anywhere. The manifest carries a
diagnostic code by design, the controller caught the exception bare, and the
subprocess's stderr was captured and dropped, so five identical codes could
have meant five different causes.

The one that succeeded is the tell: `configuration_metadata` only tars a
directory. Every producer that touches a container failed, because the units
ran under `ProtectSystem=strict` while rootful Podman needs to write container
state under /var/lib/containers and /run.
"""

from __future__ import annotations

import importlib.util
import inspect
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PODMAN_UNITS = ("aca-gx10-backup", "aca-gx10-restore-drill", "aca-gx10-storage")


def _runtime_module():
    spec = importlib.util.spec_from_file_location(
        "gx10_backup_runtime_under_test", ROOT / "scripts/gx10/backup/runtime.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_a_failed_component_command_reports_its_exit_code_and_stderr() -> None:
    runtime = _runtime_module()

    with pytest.raises(RuntimeError) as failure:
        runtime._safe_command(["/bin/sh", "-c", "echo 'pg_dump: connection refused' >&2; exit 3"])

    message = str(failure.value)
    assert "exit=3" in message
    assert "connection refused" in message


def test_command_evidence_is_bounded_and_survives_empty_stderr() -> None:
    """Unbounded command output in a log line is its own incident."""
    runtime = _runtime_module()

    assert runtime._command_evidence(b"") == "no stderr"
    bounded = runtime._command_evidence(b"x" * 10_000)
    assert len(bounded) <= runtime._STDERR_EVIDENCE_LIMIT


def test_the_controller_logs_the_reason_it_recorded_a_diagnostic_code_for(caplog) -> None:
    """The reason must be in the message, not in `extra`.

    The first attempt put the component and the failure in structured fields.
    The host formatter drops those, so the journal received the bare sentence
    "gx10 component backup failed" five times and the operator was no better
    off than with five identical diagnostic codes. This reads the line that is
    actually emitted rather than the source that emits it.
    """
    import logging
    from datetime import UTC, datetime

    from src.services.backup import gx10 as backup

    source = (ROOT / "src/services/backup/gx10.py").read_text(encoding="utf-8")
    assert "except Exception:" not in source, "a bare swallow loses the only copy of the reason"

    component = backup.BackupComponent.FALKORDB
    producers = {
        item: (lambda: b"payload") if item is not component else _raise_unreachable
        for item in backup.BackupComponent
    }
    controller = backup.GX10BackupController(
        producers=producers,
        encrypt=lambda payload, _recipient: b"age-encryption.org/v1\n" + payload,
        store=lambda _name, _payload: None,
    )

    with caplog.at_level(logging.ERROR):
        controller.run(
            recipient_catalog=backup.AgeRecipientCatalog(active="age1" + "q" * 58, retained=()),
            correlation=backup.MaintenanceCorrelation(operation_id="41", trace_id="a" * 32),
            quota=backup.BackupQuota(limit_bytes=1_000_000, used_bytes=0),
            started_at=datetime(2026, 9, 21, tzinfo=UTC),
        )

    logged = [record.getMessage() for record in caplog.records]
    reason = next((line for line in logged if "component backup failed" in line), None)
    assert reason is not None, logged
    assert "falkordb" in reason
    assert "podman is unreachable" in reason


def _raise_unreachable() -> bytes:
    raise RuntimeError("component command failed: podman-compose exit=1 podman is unreachable")


@pytest.mark.parametrize("name", PODMAN_UNITS)
def test_units_that_drive_podman_can_write_container_state(name: str) -> None:
    unit = (ROOT / f"deploy/gx10/systemd/{name}.service").read_text(encoding="utf-8")
    directives = [
        line.strip() for line in unit.splitlines() if line.strip() and not line.startswith("#")
    ]
    assert "ProtectSystem=strict" not in directives, name
    assert "ProtectSystem=full" in directives, name
    # These scripts stop a store for a consistent copy and start it again. The
    # restarted container's conmon lands in this unit's cgroup, and a oneshot's
    # default kill would stop it again the moment the unit finished.
    assert "KillMode=process" in directives, name


@pytest.mark.parametrize("name", PODMAN_UNITS)
def test_units_that_drive_podman_can_parse_the_overlay(name: str) -> None:
    """podman-compose reads the overlay on every call, and the overlay makes
    the application image and the reviewed digests mandatory. A unit without
    them fails at parse time, before touching a container: exactly the shape
    of five producers failing in a second each while the one that only tars a
    directory succeeded."""
    compose = (ROOT / "docker-compose.gx10.yml").read_text(encoding="utf-8")
    required = set(re.findall(r"\$\{(GX10_[A-Z_]+):\?", compose))
    assert required, "the overlay should still make its image pins mandatory"

    unit = (ROOT / f"deploy/gx10/systemd/{name}.service").read_text(encoding="utf-8")
    assert "EnvironmentFile=/etc/aca/gx10-images.env" in unit, name


def test_the_helper_environment_carries_the_pins_and_leaves_secrets_behind(monkeypatch) -> None:
    """Scrubbing to PATH alone is what broke five producers.

    podman-compose parses the overlay on every call and the overlay makes the
    image pins mandatory, so a helper with PATH alone fails on "set a reviewed
    application tag@sha256 digest" before touching a store. The pins are
    public references; the credentials in the same process environment are
    not, and must not follow the helper into the container engine.
    """
    from scripts.gx10.maintenance_env import component_environment

    monkeypatch.setenv("GX10_APP_IMAGE", "ghcr.io/example/app:gx10-abc@sha256:" + "a" * 64)
    monkeypatch.setenv("GX10_SQUID_DIGEST", "b" * 64)
    monkeypatch.setenv("GX10_LANGFUSE_WORKER_DIGEST", "c" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@10.89.0.251:5432/newsletters")
    monkeypatch.setenv("GX10_ADMIN_API_KEY", "must-not-travel")

    environment = component_environment()

    compose = (ROOT / "docker-compose.gx10.yml").read_text(encoding="utf-8")
    for name in set(re.findall(r"\$\{(GX10_[A-Z0-9_]+):\?", compose)):
        assert name in environment, f"{name} is mandatory in the overlay"
    assert "DATABASE_URL" not in environment
    assert "GX10_ADMIN_API_KEY" not in environment
    assert environment["PATH"]


def test_both_maintenance_runtimes_use_that_one_rule() -> None:
    """The backup and the storage monitor scrubbed identically and broke
    identically; the rule lives in one module so it cannot drift."""
    for relative in ("scripts/gx10/backup/runtime.py", "scripts/gx10/storage/runtime.py"):
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "env=component_environment()" in source, relative
        assert 'env={"PATH"' not in source, relative


@pytest.mark.parametrize("name", PODMAN_UNITS)
def test_a_timer_fired_unit_refuses_a_stale_installed_definition(name: str, tmp_path) -> None:
    """`git pull` updates /opt/aca and never /etc/systemd/system.

    Until `make install` runs, systemd keeps executing the definition it
    loaded earlier: the old sandbox, the old environment files. Three backup
    runs failed in a row against fixes that were already on disk, and nothing
    in the journal connected the two. These units are fired by timers, so no
    operator command necessarily reinstalls them first.
    """
    import subprocess

    unit = f"{name}.service"
    reviewed = ROOT / "deploy/gx10/systemd" / unit
    assert "ExecStartPre=/opt/aca/scripts/gx10/check_unit_current.sh %n" in reviewed.read_text(
        encoding="utf-8"
    )

    installed = tmp_path / "systemd"
    installed.mkdir()
    check = [str(ROOT / "scripts/gx10/check_unit_current.sh"), unit]
    environment = {
        "PATH": os.environ["PATH"],
        "GX10_ROOT_DIR": str(ROOT),
        "GX10_UNIT_DIR": str(installed),
    }

    missing = subprocess.run(check, env=environment, capture_output=True, text=True)
    assert missing.returncode == 1
    assert "not installed" in missing.stderr

    (installed / unit).write_text(reviewed.read_text(encoding="utf-8"), encoding="utf-8")
    current = subprocess.run(check, env=environment, capture_output=True, text=True)
    assert current.returncode == 0, current.stderr

    (installed / unit).write_text("[Service]\nProtectSystem=strict\n", encoding="utf-8")
    stale = subprocess.run(check, env=environment, capture_output=True, text=True)
    assert stale.returncode == 1
    assert "older installed definition" in stale.stderr
    assert "make -C" in stale.stderr, "the message must carry the fix"


def test_role_readiness_answers_inside_the_healthcheck_budget(monkeypatch) -> None:
    """Four roles ran this probe every ten seconds with a five-second timeout,
    and it ended by fetching https://api.github.com through the proxy. A TLS
    handshake with the internet, forty times a minute, does not fit in five
    seconds reliably: all four roles flapped between healthy and unhealthy
    roughly half the time while nothing was actually wrong with them.

    Squid's own healthcheck performs that handshake already, and squid:3128 is
    among the dependencies below, so an egress outage still reaches the roles.
    """
    path = ROOT / "scripts/gx10/check_role_readiness.py"
    spec = importlib.util.spec_from_file_location("gx10_role_readiness_budget", path)
    assert spec is not None and spec.loader is not None
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)

    source = path.read_text(encoding="utf-8")
    assert "api.github.com" not in source, "the probe must not reach the internet"
    assert probe.BUDGET_SECONDS < 5, "the budget must sit inside the healthcheck timeout"

    class _Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    waits: list[float] = []

    def connect(address: tuple[str, int], timeout: float) -> _Connection:
        waits.append(timeout)
        return _Connection()

    fetched: list[tuple[str, float]] = []

    def get(url: str, *, timeout: float) -> bytes:
        fetched.append((url, timeout))
        return b'{"initialized": true, "sealed": false}'

    monkeypatch.setattr(probe.socket, "create_connection", connect)
    monkeypatch.setattr(probe, "get", get)
    monkeypatch.setattr(probe.sys, "argv", [str(path), "--role", "worker"])
    monkeypatch.setenv("HTTPS_PROXY", "http://fixture:fixture@squid:3128")

    assert probe.main() == 0
    # An egress outage still reaches the roles: squid is a dependency here, and
    # its own healthcheck is the one doing the TLS handshake.
    assert ("squid", 3128) in probe.ROLE_DEPENDENCIES["worker"]
    assert waits and all(0 < wait <= probe.STEP_SECONDS for wait in waits)
    assert fetched and all(
        url.startswith("http://") and 0 < timeout <= probe.STEP_SECONDS for url, timeout in fetched
    ), fetched


def test_the_quota_counts_what_is_already_on_disk(tmp_path) -> None:
    """`used_bytes=0` handed every run the full quota again.

    The limit bounded one run and nothing bounded the directory. A GX-10 run
    writes about 42GB, dominated by ClickHouse, the timer runs daily, and
    nothing prunes: the quota is all that stands between that and a full disk.
    """
    runtime = _runtime_module()

    assert runtime._stored_bytes(tmp_path / "absent") == 0

    (tmp_path / "application_postgresql-20260922T131228Z.age").write_bytes(b"x" * 500)
    (tmp_path / "clickhouse-20260922T131228Z.age").write_bytes(b"y" * 1500)
    (tmp_path / "notes.txt").write_text("not an artifact")

    assert runtime._stored_bytes(tmp_path) == 2000

    # The scheduled run is the one writing to a directory; the synthetic
    # checkpoint stores in memory, where zero is the honest answer.
    source = (ROOT / "scripts/gx10/backup/runtime.py").read_text(encoding="utf-8")
    scheduled = source.split("def run_once()", 1)[1].split("return 0 if manifest", 1)[0]
    assert "used_bytes=_stored_bytes(args.output)" in scheduled
    assert "used_bytes=0" not in scheduled


def _write_generation(runtime, directory: Path, generation: str, *, missing: str = "") -> None:
    for component in runtime.BackupComponent:
        if component != missing:
            (directory / f"{component}-{generation}.age").write_bytes(b"artifact")


def _generations(directory: Path) -> set[str]:
    return {path.stem.rsplit("-", 1)[1] for path in directory.glob("*.age")}


def test_old_generations_are_pruned_but_never_the_newest(tmp_path) -> None:
    """Nothing pruned the output directory and it reached 112GB in five days.

    The quota alone would eventually stop the backup, which protects the disk
    by ending the backups. Pruning keeps a bounded history instead, and the
    rules that make it safe are: whole generations only, never the newest, and
    only files this module wrote.
    """
    runtime = _runtime_module()

    for generation in ("20260918T030000Z", "20260919T030000Z", "20260920T030000Z"):
        _write_generation(runtime, tmp_path, generation)
    (tmp_path / "manifest.json").write_text("{}")
    (tmp_path / "operator-notes.txt").write_text("not ours")

    removed = runtime.prune_generations(tmp_path, keep=2)

    assert removed == ["20260918T030000Z"]
    assert _generations(tmp_path) == {"20260919T030000Z", "20260920T030000Z"}
    # Files it did not write are none of its business.
    assert (tmp_path / "operator-notes.txt").exists()
    assert (tmp_path / "manifest.json").exists()

    assert runtime.prune_generations(tmp_path, keep=99) == []
    with pytest.raises(ValueError):
        runtime.prune_generations(tmp_path, keep=0)


def test_failed_runs_do_not_push_out_restorable_generations(tmp_path) -> None:
    """December 2026: seven complete generations, then nine runs that failed on
    ClickHouse alone. Counting timestamps, the next success would have deleted
    all seven."""
    runtime = _runtime_module()
    for day in range(7, 14):
        _write_generation(runtime, tmp_path, f"202612{day:02}T030000Z")
    for day in range(14, 23):
        _write_generation(runtime, tmp_path, f"202612{day}T030000Z", missing="clickhouse")
    _write_generation(runtime, tmp_path, "20261223T030000Z")

    removed = runtime.prune_generations(tmp_path, keep=3)

    assert removed == [f"202612{day:02}T030000Z" for day in range(7, 12)]
    assert {"20261212T030000Z", "20261213T030000Z", "20261223T030000Z"} <= _generations(tmp_path)

    # Once three newer complete generations exist, the leftovers go too.
    for day in (24, 25):
        _write_generation(runtime, tmp_path, f"202612{day}T030000Z")
    runtime.prune_generations(tmp_path, keep=3)
    assert _generations(tmp_path) == {f"202612{day}T030000Z" for day in (23, 24, 25)}


def test_nothing_is_pruned_until_enough_complete_generations_exist(tmp_path) -> None:
    runtime = _runtime_module()
    _write_generation(runtime, tmp_path, "20261201T030000Z", missing="clickhouse")
    _write_generation(runtime, tmp_path, "20261202T030000Z")

    assert runtime.prune_generations(tmp_path, keep=2) == []


def test_the_unit_thaws_stores_however_the_run_ended() -> None:
    unit = (ROOT / "deploy/gx10/systemd/aca-gx10-backup.service").read_text(encoding="utf-8")
    assert "ExecStopPost=/opt/aca/scripts/gx10/backup/component.sh thaw" in unit.splitlines()


def test_the_unit_states_its_retention_and_prunes_only_after_a_good_run() -> None:
    """A run that failed may have written a generation that does not restore;
    deleting older ones on the strength of it is the wrong trade."""
    unit = (ROOT / "deploy/gx10/systemd/aca-gx10-backup.service").read_text(encoding="utf-8")
    assert "--keep-generations" in unit, "the policy belongs where an operator reads it"

    source = (ROOT / "scripts/gx10/backup/runtime.py").read_text(encoding="utf-8")
    scheduled = source.split("def run_once()", 1)[1].split("if args.command ==", 1)[0]
    assert 'if manifest.outcome == "succeeded":' in scheduled
    assert scheduled.index('outcome == "succeeded"') < scheduled.index("prune_generations")


def test_a_component_larger_than_memory_fails_alone(monkeypatch) -> None:
    """The run is buffered: produce, encrypt, store, all in RAM, so a store
    costs about twice its size. A 39GB ClickHouse component was killed by the
    OOM killer and took the five artifacts beside it down with it. Until the
    pipeline streams, an oversized component must fail by itself."""
    runtime = _runtime_module()

    monkeypatch.setattr(runtime, "MAX_COMPONENT_BYTES", 64)

    small = runtime._safe_command(["/bin/sh", "-c", "printf 'x%.0s' $(seq 1 32)"])
    assert len(small) == 32

    with pytest.raises(RuntimeError) as failure:
        runtime._safe_command(["/bin/sh", "-c", "printf 'x%.0s' $(seq 1 4096)"])
    assert "exceeds the" in str(failure.value)
    assert "in-memory limit" in str(failure.value)


def test_backup_freshness_is_not_evaluated_on_every_alert_pulse() -> None:
    """251,438 spans named operation.alert.backup_freshness against single
    digits for everything else. Alert delivery wants a five-second pulse; a
    question about the last 48 hours does not, and each evaluation is a traced
    operation that lands in ClickHouse and object storage."""
    from src.queue import worker

    assert worker._BACKUP_FRESHNESS_INTERVAL_SECONDS >= 600
    assert (
        worker._BACKUP_FRESHNESS_INTERVAL_SECONDS
        > worker._WORKFLOW_ALERT_MAINTENANCE_INTERVAL_SECONDS * 100
    )

    source = inspect.getsource(worker.run_worker)
    assert "evaluate_freshness=freshness_due" in source
    assert "_BACKUP_FRESHNESS_INTERVAL_SECONDS" in source

    tick = inspect.getsource(worker._run_workflow_alert_maintenance_tick)
    assert "if evaluate_freshness:" in tick
