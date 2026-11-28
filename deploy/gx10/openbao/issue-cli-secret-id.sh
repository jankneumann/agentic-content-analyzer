#!/usr/bin/env bash
# Operator step: mint one secret_id for the aca-gx10-cli AppRole and print it once.
#
# The secret_id is the credential the CLI logs in to OpenBao with: put it in a
# password manager and export it per shell, never in .secrets.yaml or the repo.
# It lives 90 days. Revoke one early by its accessor (printed below):
#
#   sudo /opt/aca/deploy/gx10/openbao/issue-cli-secret-id.sh --revoke <accessor>
#
# Run seed-cli-secret.sh first; it creates the role.
#
#   sudo /opt/aca/deploy/gx10/openbao/issue-cli-secret-id.sh
set -euo pipefail
umask 077
BAO_ADDR="${GX10_BAO_ADDR:-http://10.89.0.250:8200/v1}"
TOKEN_FILE="${GX10_BAO_TOKEN_FILE:-/etc/aca/gx10/bao-bootstrap-token}"
ROLE_ENDPOINT="/auth/approle/role/aca-gx10-cli"
[[ -s "$TOKEN_FILE" ]] || { echo "OpenBao admin token unavailable at $TOKEN_FILE" >&2; exit 1; }

work="$(mktemp -d)"; trap 'rm -rf -- "$work"' EXIT
printf 'header = "X-Vault-Token: %s"\n' "$(<"$TOKEN_FILE")" >"$work/curl"

if [[ "${1:-}" == --revoke ]]; then
  accessor="${2:?usage: issue-cli-secret-id.sh --revoke <accessor>}"
  [[ "$accessor" =~ ^[A-Za-z0-9-]+$ ]] || { echo "not a secret_id accessor: $accessor" >&2; exit 2; }
  ACCESSOR="$accessor" jq -n '{secret_id_accessor: env.ACCESSOR}' >"$work/revoke.json"
  curl -fsS --config "$work/curl" -X POST --data-binary "@$work/revoke.json" \
    "$BAO_ADDR$ROLE_ENDPOINT/secret-id-accessor/destroy" >/dev/null
  echo "revoked secret_id accessor $accessor"
  exit 0
fi
[[ $# -eq 0 ]] || { echo "usage: issue-cli-secret-id.sh [--revoke <accessor>]" >&2; exit 2; }

role_id="$(curl -fsS --config "$work/curl" "$BAO_ADDR$ROLE_ENDPOINT/role-id" | jq -er '.data.role_id')" \
  || { echo "role aca-gx10-cli is missing; run seed-cli-secret.sh first" >&2; exit 1; }
curl -fsS --config "$work/curl" -X POST "$BAO_ADDR$ROLE_ENDPOINT/secret-id" >"$work/issued.json"
accessor="$(jq -er '.data.secret_id_accessor' "$work/issued.json")"

echo "Store BAO_SECRET_ID in a password manager now; it is not shown again." >&2
echo "BAO_ADDR=${BAO_ADDR%/v1}"
echo "BAO_SECRET_PATH=newsletter/gx10/cli"
echo "BAO_ROLE_ID=$role_id"
echo "BAO_SECRET_ID=$(jq -er '.data.secret_id' "$work/issued.json")"
echo "accessor (to revoke): $accessor" >&2
