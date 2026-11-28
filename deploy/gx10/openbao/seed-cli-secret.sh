#!/usr/bin/env bash
# Operator step: give the gx10-cli profile its own narrow OpenBao path and AppRole.
#
# Stores secret/newsletter/gx10/cli with exactly the three values the CLI sends:
#   admin_api_key            copied from secret/newsletter/gx10/runtime, so it
#                            cannot drift from the key the API checks; re-run
#                            this after rotating it
#   api_basic_auth_username  Caddy's login (prompted)
#   api_basic_auth_password  Caddy's login (prompted, hidden)
# then uploads the aca-gx10-cli policy, creates or updates the aca-gx10-cli
# AppRole, and prints its role_id. issue-cli-secret-id.sh mints the secret_id.
#
# Only caddy_password_hash reaches the host, so a mistyped password would be
# stored and fail later. The login is therefore proven against the live Caddy
# before anything is written, which needs the stack running.
#
# Values are read from the terminal, never argv: argv is world-readable in
# /proc and lands in shell history. A blank answer keeps the stored value.
#
#   sudo /opt/aca/deploy/gx10/openbao/seed-cli-secret.sh
set -euo pipefail
umask 077
BAO_ADDR="${GX10_BAO_ADDR:-http://10.89.0.250:8200/v1}"
TOKEN_FILE="${GX10_BAO_TOKEN_FILE:-/etc/aca/gx10/bao-bootstrap-token}"
ORIGIN="${GX10_CLI_ORIGIN:-https://gx10.home.arpa}"
CA_BUNDLE="${GX10_CLI_CA_BUNDLE:-/etc/aca/gx10-caddy-root.crt}"
RUNTIME_ENDPOINT="/secret/data/newsletter/gx10/runtime"
CLI_ENDPOINT="/secret/data/newsletter/gx10/cli"
POLICY_FILE="$(dirname "$0")/aca-gx10-cli.hcl"
[[ -s "$TOKEN_FILE" ]] || { echo "OpenBao admin token unavailable at $TOKEN_FILE" >&2; exit 1; }
[[ -s "$CA_BUNDLE" ]] || { echo "Caddy root CA missing at $CA_BUNDLE (docs/PROFILES.md#gx10-cliyaml)" >&2; exit 1; }

work="$(mktemp -d)"; trap 'rm -rf -- "$work"' EXIT
printf 'header = "X-Vault-Token: %s"\n' "$(<"$TOKEN_FILE")" >"$work/curl"

# Any failed read stops here: writing only the typed answers would drop the rest.
read_secret() {  # endpoint, output file; 404 means "not stored yet" only when allowed
  local status
  status="$(curl -sS --config "$work/curl" -o "$work/response.json" -w '%{http_code}' "$BAO_ADDR$1")"
  case "$status" in
    200) jq -e '.data.data | objects' "$work/response.json" >"$2" ;;
    404) [[ "${3:-}" == allow-missing ]] || { echo "$1 is missing" >&2; exit 1; }; printf '{}\n' >"$2" ;;
    *) echo "reading $1 failed with HTTP $status" >&2; exit 1 ;;
  esac
}
read_secret "$RUNTIME_ENDPOINT" "$work/runtime.json"
read_secret "$CLI_ENDPOINT" "$work/merged.json" allow-missing
jq -e '.admin_api_key | strings | length > 0' "$work/runtime.json" >/dev/null \
  || { echo "$RUNTIME_ENDPOINT has no admin_api_key" >&2; exit 1; }

stored() { jq -r --arg f "$1" 'if has($f) then "stored" else "unset" end' "$work/merged.json"; }
read -rp "api_basic_auth_username [$(stored api_basic_auth_username); blank keeps]: " username
read -rsp "api_basic_auth_password [$(stored api_basic_auth_password); blank keeps] (hidden): " password; echo >&2
set_field() {  # field, value; a blank value keeps what is stored
  [[ -n "$2" ]] || return 0
  VALUE="$2" jq --arg f "$1" '.[$f] = env.VALUE' "$work/merged.json" >"$work/next.json"
  mv -f "$work/next.json" "$work/merged.json"
}
set_field api_basic_auth_username "$username"
set_field api_basic_auth_password "$password"
jq -e 'has("api_basic_auth_username") and has("api_basic_auth_password")' "$work/merged.json" >/dev/null \
  || { echo "refusing to store the CLI secret without both basic-auth values" >&2; exit 1; }
jq --slurpfile runtime "$work/runtime.json" '.admin_api_key = $runtime[0].admin_api_key' \
  "$work/merged.json" >"$work/next.json"
mv -f "$work/next.json" "$work/merged.json"

# curl config quoting: backslash and double quote are the only escapes needed.
quote() { local v="${1//\\/\\\\}"; printf '"%s"' "${v//\"/\\\"}"; }
printf 'user = %s\n' "$(quote "$(jq -r '.api_basic_auth_username + ":" + .api_basic_auth_password' "$work/merged.json")")" >"$work/login"
login_status="$(curl -sS --config "$work/login" --cacert "$CA_BUNDLE" -o /dev/null -w '%{http_code}' "$ORIGIN/health" || true)"
[[ "$login_status" == 200 ]] || {
  echo "Caddy at $ORIGIN answered HTTP ${login_status:-none} to that login; nothing stored" >&2; exit 1; }

jq '{data: .}' "$work/merged.json" >"$work/secret.json"
curl -fsS --config "$work/curl" -X POST --data-binary "@$work/secret.json" "$BAO_ADDR$CLI_ENDPOINT" >/dev/null
jq -n --rawfile policy "$POLICY_FILE" '{policy:$policy}' >"$work/policy.json"
curl -fsS --config "$work/curl" -X PUT --data-binary "@$work/policy.json" "$BAO_ADDR/sys/policies/acl/aca-gx10-cli" >/dev/null
# 90-day secret ids, like the workstation role: an operator credential, not a service one.
printf '{"token_policies":["aca-gx10-cli"],"token_ttl":"15m","token_max_ttl":"1h","secret_id_ttl":"2160h"}\n' >"$work/role.json"
curl -fsS --config "$work/curl" -X POST --data-binary "@$work/role.json" "$BAO_ADDR/auth/approle/role/aca-gx10-cli" >/dev/null
role_id="$(curl -fsS --config "$work/curl" "$BAO_ADDR/auth/approle/role/aca-gx10-cli/role-id" | jq -er '.data.role_id')"

echo "stored admin_api_key, api_basic_auth_username, api_basic_auth_password at secret/newsletter/gx10/cli"
echo "uploaded policy aca-gx10-cli and AppRole aca-gx10-cli"
echo "BAO_ROLE_ID=$role_id"
echo "next: sudo $(dirname "$0")/issue-cli-secret-id.sh"
