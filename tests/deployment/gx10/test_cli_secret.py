"""The operator steps that give the gx10-cli profile its own OpenBao path and AppRole."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
OPENBAO = ROOT / "deploy/gx10/openbao"
SEED = OPENBAO / "seed-cli-secret.sh"
ISSUE = OPENBAO / "issue-cli-secret-id.sh"
POLICY = OPENBAO / "aca-gx10-cli.hcl"

RUNTIME = {
    "admin_api_key": "runtime-admin-key",
    "database_url": "postgresql://must-never-reach-the-cli",
    "caddy_password_hash": "$2a$14$hash",
}

# A fake curl that answers by URL. Reads (-o) get the fixture for their path,
# the Caddy login check gets FIXTURE_LOGIN_STATUS and records its config file,
# and every write is logged as its URL plus the JSON body it sent.
FAKE_CURL = r"""#!PYTHON
import json, os, sys
args = sys.argv[1:]
def opt(name):
    return args[args.index(name) + 1] if name in args else None
url = next(a for a in args if a.startswith("http"))
log = open(os.environ["FIXTURE_LOG"], "a")
if url.endswith("/health"):
    log.write(json.dumps({"login": open(opt("--config")).read()}) + "\n")
    sys.stdout.write(os.environ["FIXTURE_LOGIN_STATUS"])
    sys.exit(0)
if opt("-o"):
    key = "RUNTIME" if url.endswith("/gx10/runtime") else "CLI"
    open(opt("-o"), "w").write(json.dumps({"data": {"data": json.loads(os.environ[f"FIXTURE_{key}"])}}))
    sys.stdout.write(os.environ[f"FIXTURE_{key}_STATUS"])
    sys.exit(0)
body = opt("--data-binary")
if body:
    log.write(json.dumps({"url": url, "body": json.load(open(body[1:]))}) + "\n")
    print("{}")
elif url.endswith("/role-id"):
    print(json.dumps({"data": {"role_id": "role-123"}}))
elif url.endswith("/secret-id"):
    log.write(json.dumps({"url": url, "body": None}) + "\n")
    print(json.dumps({"data": {"secret_id": "SECRET-ID-xyz", "secret_id_accessor": "acc-1"}}))
"""


def _run(
    tmp_path: Path,
    script: Path,
    *args: str,
    answers: list[str] | None = None,
    runtime: dict[str, Any] | None = None,
    runtime_status: str = "200",
    cli: dict[str, Any] | None = None,
    cli_status: str = "404",
    login_status: str = "200",
    with_ca: bool = True,
) -> tuple[subprocess.CompletedProcess[str], list[dict[str, Any]]]:
    token = tmp_path / "token"
    token.write_text("root")
    ca = tmp_path / "root.crt"
    if with_ca:
        ca.write_text("-----BEGIN CERTIFICATE-----\n")
    tools = tmp_path / "bin"
    tools.mkdir(exist_ok=True)
    (tools / "curl").write_text(FAKE_CURL.replace("PYTHON", sys.executable))
    (tools / "curl").chmod(0o700)
    log = tmp_path / "calls"
    log.unlink(missing_ok=True)
    result = subprocess.run(
        [script, *args],
        input="".join(f"{answer}\n" for answer in answers or []),
        env=os.environ
        | {
            "PATH": f"{tools}:{os.environ['PATH']}",
            "GX10_BAO_TOKEN_FILE": str(token),
            "GX10_BAO_ADDR": "http://openbao.test/v1",
            "GX10_CLI_ORIGIN": "https://gx10.test",
            "GX10_CLI_CA_BUNDLE": str(ca),
            "FIXTURE_LOG": str(log),
            "FIXTURE_RUNTIME": json.dumps(RUNTIME if runtime is None else runtime),
            "FIXTURE_RUNTIME_STATUS": runtime_status,
            "FIXTURE_CLI": json.dumps(cli or {}),
            "FIXTURE_CLI_STATUS": cli_status,
            "FIXTURE_LOGIN_STATUS": login_status,
        },
        capture_output=True,
        text=True,
    )
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return result, calls


def _writes(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [call for call in calls if "url" in call]


# ── Policy ──────────────────────────────────────────────────────────────


def test_policy_reads_only_the_cli_path() -> None:
    paths = dict(re.findall(r'path "([^"]+)" \{\s*capabilities = \[([^\]]*)\]', POLICY.read_text()))

    assert paths == {
        "secret/data/newsletter/gx10/cli": '"read"',
        "auth/token/lookup-self": '"read"',
        "auth/token/renew-self": '"update"',
    }


# ── Seed ────────────────────────────────────────────────────────────────


def test_first_seed_stores_exactly_the_three_cli_values(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, SEED, answers=["operator", "caddy-pass"])

    assert result.returncode == 0, result.stderr
    secret, policy, role = _writes(calls)
    assert secret["url"].endswith("/secret/data/newsletter/gx10/cli")
    assert secret["body"] == {
        "data": {
            "admin_api_key": "runtime-admin-key",
            "api_basic_auth_username": "operator",
            "api_basic_auth_password": "caddy-pass",
        }
    }
    assert policy["url"].endswith("/sys/policies/acl/aca-gx10-cli")
    assert policy["body"]["policy"] == POLICY.read_text()
    assert role["url"].endswith("/auth/approle/role/aca-gx10-cli")
    assert role["body"]["token_policies"] == ["aca-gx10-cli"]
    assert "BAO_ROLE_ID=role-123" in result.stdout
    assert "caddy-pass" not in result.stdout + result.stderr
    assert "runtime-admin-key" not in result.stdout + result.stderr


def test_the_login_is_proven_through_a_config_file_not_argv(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, SEED, answers=["operator", 'pa"ss\\word'])

    assert result.returncode == 0, result.stderr
    (login,) = [call["login"] for call in calls if "login" in call]
    assert login == 'user = "operator:pa\\"ss\\\\word"\n'


def test_a_login_caddy_refuses_stores_nothing(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, SEED, answers=["operator", "typo"], login_status="401")

    assert result.returncode != 0
    assert "answered HTTP 401" in result.stderr
    assert _writes(calls) == []


def test_rotation_keeps_blank_answers_and_recopies_the_runtime_admin_key(tmp_path: Path) -> None:
    stored = {
        "admin_api_key": "old-admin-key",
        "api_basic_auth_username": "operator",
        "api_basic_auth_password": "kept-pass",
    }
    result, calls = _run(tmp_path, SEED, answers=["", ""], cli=stored, cli_status="200")

    assert result.returncode == 0, result.stderr
    assert _writes(calls)[0]["body"]["data"] == stored | {"admin_api_key": "runtime-admin-key"}


def test_a_failed_read_never_overwrites_the_stored_values(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, SEED, answers=["operator", "pass"], cli_status="503")

    assert result.returncode != 0
    assert "HTTP 503" in result.stderr
    assert _writes(calls) == []


def test_refuses_without_a_runtime_admin_key(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, SEED, answers=["operator", "pass"], runtime={})

    assert result.returncode != 0
    assert "no admin_api_key" in result.stderr
    assert _writes(calls) == []


def test_refuses_half_a_basic_auth_pair(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, SEED, answers=["operator", ""])

    assert result.returncode != 0
    assert "both basic-auth values" in result.stderr
    assert _writes(calls) == []


def test_refuses_without_the_root_ca(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, SEED, answers=["operator", "pass"], with_ca=False)

    assert result.returncode != 0
    assert "root CA missing" in result.stderr
    assert calls == []


# ── Issue / revoke ──────────────────────────────────────────────────────


def test_issue_prints_the_login_environment_once(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, ISSUE)

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "BAO_ADDR=http://openbao.test",
        "BAO_SECRET_PATH=newsletter/gx10/cli",
        "BAO_ROLE_ID=role-123",
        "BAO_SECRET_ID=SECRET-ID-xyz",
    ]
    assert "acc-1" in result.stderr
    assert [call["url"] for call in calls] == [
        "http://openbao.test/v1/auth/approle/role/aca-gx10-cli/secret-id"
    ]


def test_revoke_destroys_one_secret_id_by_accessor(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, ISSUE, "--revoke", "acc-1")

    assert result.returncode == 0, result.stderr
    assert calls == [
        {
            "url": "http://openbao.test/v1/auth/approle/role/aca-gx10-cli/secret-id-accessor/destroy",
            "body": {"secret_id_accessor": "acc-1"},
        }
    ]


def test_revoke_rejects_a_malformed_accessor(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, ISSUE, "--revoke", "acc; rm -rf /")

    assert result.returncode == 2
    assert calls == []


# ── What the CLI reads back ─────────────────────────────────────────────


def test_the_cli_profile_takes_its_credentials_from_the_cli_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OpenBao outranks the profile, so its ``${VAR:-}`` blanks never mask a stored value."""
    import base64
    from unittest.mock import MagicMock, patch

    import certifi
    import httpx

    from src.clients.api_connection import api_connection_options
    from src.config.bao_secrets import clear_bao_cache
    from src.config.settings import Settings

    for name in ("API_BASIC_AUTH_USERNAME", "API_BASIC_AUTH_PASSWORD", "ADMIN_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PROFILE", "gx10-cli")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-for-ci")
    monkeypatch.setenv("BAO_ADDR", "http://openbao.test:8200")
    monkeypatch.setenv("BAO_SECRET_PATH", "newsletter/gx10/cli")
    monkeypatch.setenv("BAO_ROLE_ID", "role-123")
    monkeypatch.setenv("BAO_SECRET_ID", "SECRET-ID-xyz")
    # The profile defaults to /etc/aca/gx10-caddy-root.crt, which CI runners lack.
    monkeypatch.setenv("API_CA_BUNDLE", certifi.where())

    client = MagicMock()
    client.auth.approle.login.return_value = {"auth": {"lease_duration": 900}}
    client.is_authenticated.return_value = True
    client.secrets.kv.v2.read_secret_version.return_value = {
        "data": {
            "data": {
                "admin_api_key": "a" * 40,
                "api_basic_auth_username": "operator",
                "api_basic_auth_password": "caddy-pass",
            }
        }
    }
    hvac = MagicMock()
    hvac.Client.return_value = client

    clear_bao_cache()
    try:
        with patch("src.config.bao_secrets.hvac", hvac):
            settings = Settings(_env_file=None)
    finally:
        clear_bao_cache()

    client.secrets.kv.v2.read_secret_version.assert_called_once()
    assert (
        client.secrets.kv.v2.read_secret_version.call_args.kwargs["path"] == "newsletter/gx10/cli"
    )
    assert settings.admin_api_key == "a" * 40
    auth = api_connection_options(settings)["auth"]
    request = next(auth.auth_flow(httpx.Request("GET", "https://gx10.home.arpa/health")))
    assert (
        request.headers["Authorization"]
        == "Basic " + base64.b64encode(b"operator:caddy-pass").decode()
    )


def test_the_cli_profile_exports_no_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    """The base profile's Langfuse Cloud host must not receive gx-10 CLI traces."""
    from src.config.bao_secrets import clear_bao_cache
    from src.config.settings import Settings

    for name in ("OBSERVABILITY_PROVIDER", "OTEL_ENABLED", "BAO_ADDR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PROFILE", "gx10-cli")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-for-ci")

    clear_bao_cache()
    settings = Settings(_env_file=None)

    assert settings.observability_provider == "noop"
    assert settings.otel_enabled is False
