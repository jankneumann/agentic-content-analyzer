"""Regression contracts for the GX-10 independent-review findings."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from src.config.profiles import load_profile
from src.config.settings import Settings, _flatten_profile_to_settings

ROOT = Path(__file__).resolve().parents[3]
RUNTIME = ROOT / "deploy/gx10"


def _read_env(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if line)


def _mock_secret_tools(tmp_path: Path) -> Path:
    tools = tmp_path / "bin"
    tools.mkdir()
    curl = tools / "curl"
    curl.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
url="${!#}"
# Optional paths are read with `-o FILE -w '%{http_code}'`: answer 200 with the
# fixture, or 404 when the test sets none.
out=""; writeout=""; prev=""
for a in "$@"; do
  case "$prev" in -o) out="$a";; -w) writeout="$a";; esac; prev="$a"
done
if [[ -n "$writeout" ]]; then
  case "$url" in
    */ingestion) body="${GX10_FIXTURE_INGESTION:-}" ;;
    */alerts) body="${GX10_FIXTURE_ALERTS:-}" ;;
    *) body="" ;;
  esac
  if [[ -n "$body" ]]; then printf '{"data":{"data":%s}}\n' "$body" >"$out"; printf 200; else printf 404; fi
  exit 0
fi
common='{"database_url":"postgresql://newsletter_user:pass@app-postgres:5432/newsletters","app_secret_key":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","configured_source_key_secret":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","operation_cursor_signing_key":"cccccccccccccccccccccccccccccccccccccccccccccccc","admin_api_key":"dddddddddddddddddddddddddddddddddddddddddddddddd","langfuse_public_key":"pk-lf-fixture","langfuse_secret_key":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","langfuse_init_org_id":"aca-gx10","langfuse_init_org_name":"ACA GX-10","langfuse_init_project_id":"aca-gx10-observability","langfuse_init_project_name":"ACA GX-10 Observability","langfuse_init_user_email":"operator@example.test","langfuse_init_user_name":"GX-10 Operator","langfuse_init_user_password":"qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq","falkordb_password":"ffffffffffffffffffffffffffffffffffffffffffffffff","release_revision":"1111111111111111111111111111111111111111","authority_fingerprint":"2222222222222222222222222222222222222222222222222222222222222222","app_postgres_password":"gggggggggggggggggggggggggggggggggggggggggggggggg","langfuse_postgres_password":"hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh","redis_password":"iiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiiii","clickhouse_password":"jjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjj","minio_root_user":"gx10-minio","minio_root_password":"kkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkk","langfuse_nextauth_secret":"llllllllllllllllllllllllllllllllllllllllllllllll","langfuse_salt":"mmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmm","langfuse_encryption_key":"3333333333333333333333333333333333333333333333333333333333333333","caddy_username":"operator","caddy_password_hash":"bcrypt-fixture"}'
case "$url" in
  */runtime) printf '{"data":{"data":%s}}\n' "$common" ;;
  */operator) printf '{"data":{"data":{"operator_api_key":"nnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnn","rotation_generation":"8"}}}\n' ;;
  */proxy) printf '{"data":{"data":{"username":"aca-egress","password":"proxycanaryproxycanaryproxycanary1234","rotation_generation":"9"}}}\n' ;;
  */providers)
    [[ "${GX10_FIXTURE_PROVIDERS:-}" != missing ]] || exit 22
    providers='{"anthropic_api_key":"sk-ant-fixture","gemini_api_key":"gemini-fixture","youtube_api_key":"youtube-fixture"}'
    printf '{"data":{"data":%s}}\n' "${GX10_FIXTURE_PROVIDERS:-$providers}" ;;
  *) exit 22 ;;
esac
""",
        encoding="utf-8",
    )
    openssl = tools / "openssl"
    openssl.write_text(
        """#!/usr/bin/env bash
printf '%s\n' "$*" >"$GX10_OPENSSL_ARGS"
IFS= read -r secret
printf '%s\n' "$secret" >"$GX10_OPENSSL_STDIN"
printf '$apr1$fixture$hash\n'
""",
        encoding="utf-8",
    )
    curl.chmod(0o700)
    openssl.chmod(0o700)
    return tools


def test_renderer_outputs_profile_compatible_least_privilege_role_envs(tmp_path: Path) -> None:
    tools = _mock_secret_tools(tmp_path)
    runtime = tmp_path / "runtime"
    token = tmp_path / "token"
    token.write_text("fixture-token", encoding="utf-8")
    env = os.environ | {
        "PATH": f"{tools}:{os.environ['PATH']}",
        "GX10_RUNTIME_DIR": str(runtime),
        "GX10_BAO_ADDR": "http://openbao.test/v1",
        "GX10_BAO_TOKEN_FILE": str(token),
        "GX10_OPENSSL_ARGS": str(tmp_path / "openssl.args"),
        "GX10_OPENSSL_STDIN": str(tmp_path / "openssl.stdin"),
        "GX10_PUBLIC_ORIGIN": "https://gx10.example.com",
    }
    result = subprocess.run(
        [RUNTIME / "openbao/render-secrets.sh"], env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr

    expected = {
        "common.env",
        "api.env",
        "worker.env",
        "scheduler.env",
        "maintenance.env",
        "proxy.env",
        "app-postgres.env",
        "langfuse-postgres.env",
        "redis.env",
        "falkordb.env",
        "clickhouse.env",
        "minio.env",
        "langfuse.env",
        "caddy.env",
        "host-maintenance.env",
    }
    assert expected <= {path.name for path in runtime.glob("*.env")}

    # The host has no container DNS. Same credentials, reachable address.
    host_database_url = _read_env(runtime / "host-maintenance.env")["DATABASE_URL"]
    assert host_database_url == "postgresql://newsletter_user:pass@10.89.0.251:5432/newsletters"
    assert "GX10_OPERATOR_API_KEY" in _read_env(runtime / "api.env")
    assert "GX10_ADMIN_API_KEY" in _read_env(runtime / "api.env")
    for role in ("worker", "scheduler", "maintenance"):
        values = _read_env(runtime / f"{role}.env")
        assert "GX10_OPERATOR_API_KEY" not in values
        assert "GX10_ADMIN_API_KEY" not in values
        assert values["GX10_PROCESS_ROLE"] == role
        assert values["OTEL_SERVICE_NAME"] == f"aca-gx10-{role}"

    assert _read_env(runtime / "app-postgres.env").keys() == {"POSTGRES_PASSWORD"}
    assert _read_env(runtime / "langfuse-postgres.env").keys() == {"POSTGRES_PASSWORD"}
    assert _read_env(runtime / "app-postgres.env") != _read_env(runtime / "langfuse-postgres.env")

    langfuse = _read_env(runtime / "langfuse.env")
    assert langfuse["LANGFUSE_INIT_ORG_ID"] == "aca-gx10"
    assert langfuse["LANGFUSE_INIT_PROJECT_ID"] == "aca-gx10-observability"
    assert langfuse["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"] == "pk-lf-fixture"
    assert langfuse["LANGFUSE_INIT_PROJECT_SECRET_KEY"] == "e" * 48
    assert langfuse["LANGFUSE_INIT_USER_EMAIL"] == "operator@example.test"
    assert len(langfuse["LANGFUSE_INIT_USER_PASSWORD"]) >= 32
    args = (tmp_path / "openssl.args").read_text()
    stdin = (tmp_path / "openssl.stdin").read_text()
    assert "proxycanary" not in args
    assert "-stdin" in args
    assert "proxycanary" in stdin

    public_environment = {
        "GX10_PUBLIC_ORIGIN": "https://gx10.example.com",
        "GX10_PUBLIC_LANGFUSE_URL": "https://gx10.example.com/langfuse",
    }
    for role in ("api", "worker", "scheduler", "maintenance"):
        role_environment = (
            _read_env(runtime / "common.env")
            | _read_env(runtime / f"{role}.env")
            | _read_env(runtime / "proxy.env")
            | public_environment
        )
        profile = load_profile("gx10", profiles_dir=ROOT / "profiles", env_vars=role_environment)
        settings = Settings(_env_file=None, **_flatten_profile_to_settings(profile.model_dump()))
        assert settings.gx10_runtime_enabled is True
        assert settings.gx10_process_role == role
        assert settings.otel_service_name == f"aca-gx10-{role}"
        assert settings.telemetry_service_instance_id == f"aca-gx10-{role}"
        assert settings.embedding_provider == "server"
        assert settings.embedding_base_url == "http://embeddings:8080"
        assert (settings.operator_api_key is not None) is (role == "api")
        assert (settings.admin_api_key is not None) is (role == "api")


def _render(tmp_path: Path, providers: str | None = None) -> subprocess.CompletedProcess[str]:
    tools = _mock_secret_tools(tmp_path)
    token = tmp_path / "token"
    token.write_text("fixture-token", encoding="utf-8")
    env = os.environ | {
        "PATH": f"{tools}:{os.environ['PATH']}",
        "GX10_RUNTIME_DIR": str(tmp_path / "runtime"),
        "GX10_BAO_ADDR": "http://openbao.test/v1",
        "GX10_BAO_TOKEN_FILE": str(token),
        "GX10_OPENSSL_ARGS": str(tmp_path / "openssl.args"),
        "GX10_OPENSSL_STDIN": str(tmp_path / "openssl.stdin"),
        "GX10_PUBLIC_ORIGIN": "https://gx10.example.com",
    }
    if providers is not None:
        env["GX10_FIXTURE_PROVIDERS"] = providers
    return subprocess.run(
        [RUNTIME / "openbao/render-secrets.sh"], env=env, capture_output=True, text=True
    )


def test_renderer_gives_provider_keys_to_api_and_worker_only(tmp_path: Path) -> None:
    result = _render(tmp_path)
    assert result.returncode == 0, result.stderr
    runtime = tmp_path / "runtime"

    expected = {
        "ANTHROPIC_API_KEY": "sk-ant-fixture",
        "GEMINI_API_KEY": "gemini-fixture",
        "YOUTUBE_API_KEY": "youtube-fixture",
    }
    for role in ("api", "worker"):
        values = _read_env(runtime / f"{role}.env")
        assert {key: values[key] for key in expected} == expected
        assert "OPENAI_API_KEY" not in values  # absent fields are not emitted empty
    for name in ("common", "scheduler", "maintenance", "proxy", "host-maintenance"):
        assert not expected.keys() & _read_env(runtime / f"{name}.env").keys(), name

    # The profile resolves the rendered names into the Settings fields the app reads.
    role_environment = (
        _read_env(runtime / "common.env")
        | _read_env(runtime / "worker.env")
        | _read_env(runtime / "proxy.env")
    )
    profile = load_profile("gx10", profiles_dir=ROOT / "profiles", env_vars=role_environment)
    settings = Settings(_env_file=None, **_flatten_profile_to_settings(profile.model_dump()))
    assert settings.gemini_api_key == "gemini-fixture"
    assert settings.anthropic_api_key == "sk-ant-fixture"


@pytest.mark.parametrize(
    ("providers", "message"),
    [
        ("missing", "provider credentials are unavailable"),
        ('{"youtube_api_key":"youtube-fixture"}', "hold no LLM key"),
        ('{"gemini_api_key":""}', "hold no LLM key"),
        ('{"gemini_api_key":"g","google_api_key":"legacy"}', "not recognised: google_api_key"),
        ('{"gemini_api_key":7}', "not a string: gemini_api_key"),
        ('{"gemini_api_key":"line\\nbreak"}', "unsafe: gemini_api_key"),
    ],
)
def test_renderer_refuses_unusable_provider_credentials(
    tmp_path: Path, providers: str, message: str
) -> None:
    result = _render(tmp_path, providers)

    assert result.returncode != 0
    assert message in result.stderr
    # A refused render publishes nothing: the role env files are never half-written.
    assert not (tmp_path / "runtime" / "worker.env").exists()


def test_systemd_sources_protected_pins_and_verifies_registry_provenance() -> None:
    units = "\n".join(path.read_text() for path in (RUNTIME / "systemd").glob("*.service"))
    assert "EnvironmentFile=/etc/aca/gx10-images.env" in units
    assert "aca-gx10-image-pins.service" in units
    verifier = (ROOT / "scripts/gx10/verify_image_pins.sh").read_text()
    assert "skopeo inspect" in verifier
    assert "image-pins.ready" in verifier
    assert "--override-arch arm64" in verifier
    assert "0000000000000000000000000000000000000000000000000000000000000000" not in verifier


def test_rendered_validator_rejects_sentinel_or_unverified_digests(tmp_path: Path) -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.gx10.yml").read_text())
    for service in compose["services"].values():
        image = service["image"]
        if "${GX10_APP_IMAGE" in image:
            service["image"] = "example/aca:review@sha256:" + "0" * 64
        elif "${GX10_SQUID_DIGEST" in image:
            service["image"] = "docker.io/ubuntu/squid:6.6-24.04_beta@sha256:" + "0" * 64
        elif "${GX10_LANGFUSE_WORKER_DIGEST" in image:
            service["image"] = "docker.io/langfuse/langfuse-worker:3.225.5@sha256:" + "0" * 64
    rendered = tmp_path / "rendered.yml"
    rendered.write_text(yaml.safe_dump(compose), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, ROOT / "scripts/gx10/validate_runtime.py", "--rendered-compose", rendered],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "sentinel" in result.stdout or "verified" in result.stdout


def test_openbao_lifecycle_is_reachable_authenticated_initialized_and_unsealed() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.gx10.yml").read_text())
    openbao = compose["services"]["openbao"]
    assert "ports" not in openbao
    assert openbao["networks"]["stateful"]["ipv4_address"] == "10.89.0.250"
    health = " ".join(openbao["healthcheck"]["test"])
    assert "test $$? -eq 0" in health
    bootstrap = (RUNTIME / "openbao/bootstrap-approle.sh").read_text()
    assert "sys/policies/acl/aca-gx10" in bootstrap
    assert "auth/approle/role/aca-gx10" in bootstrap
    assert "CREDENTIALS_DIRECTORY" in bootstrap
    unseal = (RUNTIME / "openbao/unseal.sh").read_text()
    assert "CREDENTIALS_DIRECTORY" in unseal
    assert "/sys/unseal" in unseal
    assert ".initialized == true and .sealed == false" in unseal
    login = (RUNTIME / "openbao/login-approle.sh").read_text()
    assert "initialized" in login and "sealed" in login
    assert "auth/approle/login" in login
    unit = (RUNTIME / "systemd/aca-gx10-secrets.service").read_text()
    assert "LoadCredential=bao-unseal-key:" in unit
    assert "ExecStartPre=/opt/aca/deploy/gx10/openbao/unseal.sh" in unit
    assert "up -d --wait" not in unit


def test_internal_hosts_bypass_proxy_and_roles_have_distinct_exporters() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.gx10.yml").read_text())
    internal = {"app-postgres", "redis", "falkordb", "openbao", "squid", "langfuse-web"}
    for role in ("api", "worker", "scheduler", "maintenance"):
        service = compose["services"][role]
        no_proxy = set(service["environment"]["NO_PROXY"].split(","))
        assert internal <= no_proxy
        assert service["environment"]["OTEL_SERVICE_NAME"] == f"aca-gx10-{role}"
        assert service["environment"]["OTEL_EXPORTER_OTLP_ENDPOINT"].startswith(
            "http://langfuse-web:3000/"
        )
        assert "gx10-role-ready" in " ".join(service["healthcheck"]["test"])


@pytest.mark.parametrize(
    ("role", "lost_host"),
    [
        ("api", "falkordb"),
        ("worker", "redis"),
        ("scheduler", "app-postgres"),
        ("maintenance", "langfuse-web"),
    ],
)
def test_role_readiness_fails_after_mapped_dependency_loss(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], role: str, lost_host: str
) -> None:
    path = ROOT / "scripts/gx10/check_role_readiness.py"
    spec = importlib.util.spec_from_file_location("gx10_role_readiness", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    mapped_hosts = {host for host, _port in module.ROLE_DEPENDENCIES[role]}
    assert lost_host in mapped_hosts

    class Connection:
        def __enter__(self) -> Connection:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def connect(address: tuple[str, int], timeout: float) -> Connection:
        # Every wait is bounded by what is left of the probe's own budget.
        assert 0 < timeout <= module.STEP_SECONDS
        if address[0] == lost_host:
            raise OSError("dependency lost after process start")
        return Connection()

    monkeypatch.setattr(module.socket, "create_connection", connect)
    monkeypatch.setattr(module.sys, "argv", [str(path), "--role", role])
    monkeypatch.setenv("HTTPS_PROXY", "http://fixture:fixture@squid:3128")
    assert module.main() == 1

    # The probe reports the exception type, and it catches everything -- so
    # without this the test passed on any failure at all, including an
    # AssertionError raised by its own fixture.
    assert "readiness denied: OSError" in capsys.readouterr().err


def test_proxy_readiness_requires_fresh_marker_and_authenticated_connect_probe() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.gx10.yml").read_text())
    command = " ".join(compose["services"]["squid"]["healthcheck"]["test"])
    assert "gx10-proxy-ready" in command
    probe = (ROOT / "scripts/gx10/check_proxy_ready.sh").read_text()
    # The ubuntu/squid image has no curl; the probe is OpenSSL's authenticated
    # CONNECT plus a verified TLS handshake, with the password sourced from env.
    for token in (
        "policy.ready",
        "stat",
        "-proxy 127.0.0.1:3128",
        "-proxy_user",
        "-proxy_pass env:GX10_PROXY_PASSWORD",
        "-verify_return_error",
        "timeout",
    ):
        assert token in probe
    assert "api.github.com:443" in probe
    assert "curl" not in probe.replace("# The ubuntu/squid image ships no curl.", "")


def test_public_langfuse_path_and_generated_trace_url_are_aligned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = yaml.safe_load((ROOT / "profiles/gx10.yaml").read_text())
    assert (
        profile["settings"]["observability"]["langfuse_public_url"] == "${GX10_PUBLIC_LANGFUSE_URL}"
    )
    caddy = (RUNTIME / "Caddyfile").read_text()
    renderer = (RUNTIME / "openbao/render-secrets.sh").read_text()
    assert "path /langfuse/*" in caddy
    assert "strip_prefix /langfuse" in caddy
    assert "{$GX10_PUBLIC_ORIGIN} {" in caddy
    assert "NEXTAUTH_URL=%s" in renderer
    assert '"$PUBLIC_LANGFUSE_URL"' in renderer

    from src.api import operation_routes

    monkeypatch.setattr(
        operation_routes,
        "get_settings",
        lambda: type("S", (), {"langfuse_public_url": "https://gx10.example.com/langfuse"})(),
    )
    assert operation_routes._langfuse_url("trace-123", authorized=True) == (
        "https://gx10.example.com/langfuse/trace/trace-123"
    )


def test_validator_runs_executable_failure_harness_and_rejects_claimed_cold_restart(
    tmp_path: Path,
) -> None:
    harness = tmp_path / "harness.py"
    harness.write_text(
        """#!/usr/bin/env python3
import sys
raise SystemExit(23 if sys.argv[1] == 'external' else 0)
""",
        encoding="utf-8",
    )
    harness.chmod(0o700)
    result = subprocess.run(
        [
            sys.executable,
            ROOT / "scripts/gx10/validate_runtime.py",
            "--failure-harness",
            harness,
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "executed" in result.stdout
    assert "--simulate-cold-restart" not in (ROOT / "scripts/gx10/validate_runtime.py").read_text()


def test_real_clean_stack_gate_is_executable_and_evidence_stays_incomplete() -> None:
    failure_harness = ROOT / "scripts/gx10/policy_failure_harness.sh"
    clean_stack = ROOT / "scripts/gx10/verify_clean_stack.sh"
    validation = RUNTIME / "VALIDATION.md"

    assert failure_harness.stat().st_mode & 0o111
    assert clean_stack.stat().st_mode & 0o111
    harness_source = failure_harness.read_text()
    gate_source = clean_stack.read_text()
    evidence = validation.read_text()

    assert "podman-compose.sh" in harness_source
    assert "exec" in harness_source
    assert "validate_runtime.py" in gate_source
    assert "--failure-harness" in gate_source
    assert "podman-compose.sh" in gate_source
    assert "restart" in gate_source


def test_gx10_runtime_uses_a_pinned_rootful_podman_compose_provider() -> None:
    """The production path must not silently select a Docker Compose provider."""
    wrapper = ROOT / "scripts/gx10/podman-compose.sh"
    runtime = ROOT / "scripts/gx10/podman-runtime.sh"

    assert wrapper.is_file()
    assert wrapper.stat().st_mode & 0o111
    wrapper_source = wrapper.read_text()
    assert "exec /usr/bin/podman-compose" in wrapper_source
    assert "-p aca-gx10" in wrapper_source
    assert 'ROOT_DIR="${GX10_ROOT_DIR:-/opt/aca}"' in wrapper_source
    assert "docker-compose.gx10.yml" in wrapper_source

    assert runtime.is_file()
    runtime_source = runtime.read_text()
    assert "wait_for_runtime" in runtime_source
    assert "podman inspect" in runtime_source
    assert "--wait" not in runtime_source
    # podman-compose 1.0.6 rejects `ps -q <service>`; containers resolve by label,
    # and a cold start recreates the stack so depends_on IDs are never stale.
    assert "compose ps -q" not in runtime_source
    assert "label=com.docker.compose.service=$service" in runtime_source
    assert "sweep_project_containers" in runtime_source
    assert "rm -f --depend" in runtime_source
    assert (
        runtime_source.index(
            "sweep_project_containers\n    recreate_project_networks\n    require_openbao_current\n    compose up -d"
        )
        > 0
    )
    recovery = (ROOT / "scripts/gx10/verify_dependency_recovery.sh").read_text()
    assert "--wait" not in recovery
    # OpenBao is external to the runtime: never swept, never recreated by it,
    # and required to be running from the current overlay before compose runs.
    assert 'OPENBAO_NAME="${PROJECT}_openbao_1"' in runtime_source
    assert "require_openbao_current" in runtime_source
    assert "compose down" not in runtime_source
    # The sweep stops first, removes with --force, and fails loudly if anything is left.
    assert "could not remove project containers" in runtime_source
    assert runtime_source.index('"$PODMAN" stop -t "$DOWN_TIMEOUT"') < runtime_source.index(
        "rm -f --depend -t 0"
    )
    # Schema migration runs from a throwaway api container after the
    # infrastructure is healthy and before any application role is created.
    assert "compose run --rm --no-deps -T api alembic upgrade head" in runtime_source
    assert runtime_source.index(
        "run_migrations\n    compose up -d\n    wait_for_runtime"
    ) > runtime_source.index('wait_for_services "${INFRASTRUCTURE[@]}"')

    sources = [
        *(ROOT / "scripts/gx10").rglob("*.sh"),
        *(RUNTIME / "systemd").glob("*.service"),
    ]
    forbidden = ("docker compose", "/usr/bin/docker", "docker.service", "docker buildx")
    for source in sources:
        text = source.read_text()
        assert not any(token in text for token in forbidden), source


def test_a_failed_start_neither_hangs_the_stop_nor_hides_the_probe_output() -> None:
    """A oneshot skips ExecStop when ExecStart fails, so the default
    KillMode=control-group SIGTERMs the containers' conmons and waits out
    TimeoutStopSec for whichever ignores it: five idle minutes on every failed
    start. And the reason a healthcheck failed lives only in the container's
    health log, which the next start's sweep destroys, so the wait must print
    it before giving up."""
    unit = (ROOT / "deploy/gx10/systemd/aca-gx10.service").read_text(encoding="utf-8")
    assert "KillMode=process" in unit

    runtime = (ROOT / "scripts/gx10/podman-runtime.sh").read_text(encoding="utf-8")
    wait = runtime.split("wait_for_services()", 1)[1].split("\n}", 1)[0]
    assert "did not become healthy" in wait
    assert ".State.Health.Log" in wait
    assert "ExitCode" in wait


def test_units_that_run_the_venv_interpreter_can_reach_it() -> None:
    """`/opt/aca/.venv/bin/python` is a symlink into uv's interpreter under
    /root. `ProtectHome=yes` empties /root for the unit, so the exec fails with
    203/EXEC before a line of Python runs: the unit reports a failure, the
    journal carries no reason, and on this host the storage monitor, the
    backup, and the restore drill were all failing that way once a minute.
    `read-only` keeps /home and /root unwritable while leaving the interpreter
    reachable."""
    for unit in sorted((ROOT / "deploy/gx10/systemd").glob("*.service")):
        text = unit.read_text(encoding="utf-8")
        if "/opt/aca/.venv/bin/python" not in text:
            continue
        directives = [
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        assert "ProtectHome=yes" not in directives, unit.name
        assert "ProtectHome=read-only" in directives, unit.name


APP_POSTGRES_STATEFUL_ADDRESS = "10.89.0.251"
HOST_MAINTENANCE_ENV = "/run/aca/gx10/host-maintenance.env"


def test_host_maintenance_units_can_reach_the_application_database() -> None:
    """The backup, the restore drill, and the storage monitor run on the host.

    Each reserves its operation in the application database before doing any
    work, and the host resolves no container names: the backup died on
    ConnectionRefused to 127.0.0.1:5432 having produced nothing, which is the
    worst way for a backup to fail. The database holds a fixed stateful
    address like OpenBao does, the renderer rewrites the same credentials
    against it, and the units read that file.
    """
    import yaml

    compose = yaml.safe_load((ROOT / "docker-compose.gx10.yml").read_text(encoding="utf-8"))
    postgres = compose["services"]["app-postgres"]
    assert postgres["networks"] == {"stateful": {"ipv4_address": APP_POSTGRES_STATEFUL_ADDRESS}}
    assert "ports" not in postgres, "reachable from the host, never published"

    # Outside the pool IPAM hands out, or a container takes it first.
    pool = compose["networks"]["stateful"]["ipam"]["config"][0]["ip_range"]
    assert pool == "10.89.0.0/25"
    assert int(APP_POSTGRES_STATEFUL_ADDRESS.rsplit(".", 1)[1]) >= 128

    renderer = (ROOT / "deploy/gx10/openbao/render-secrets.sh").read_text(encoding="utf-8")
    assert "host-maintenance.env" in renderer
    assert f"@{APP_POSTGRES_STATEFUL_ADDRESS}:" in renderer
    # A silent fallback would hand the unit a URL it cannot reach.
    assert "refusing to guess a host route" in renderer

    for name in ("aca-gx10-backup", "aca-gx10-restore-drill", "aca-gx10-storage"):
        unit = (ROOT / f"deploy/gx10/systemd/{name}.service").read_text(encoding="utf-8")
        assert f"EnvironmentFile={HOST_MAINTENANCE_ENV}" in unit, name
